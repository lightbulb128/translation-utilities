"""Torch ports of koharu's LaMa and AOT inpainting processors.

The architectures are inference-only ports of
https://github.com/mayocream/lama-manga (LaMa FFC generator) and
https://github.com/mayocream/aot-inpainting (BallonsTranslator AOT generator).
State-dict names match the published safetensors files exactly.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

torch = None  # imported by ``_torch()`` so the base app stays import-light


def _torch():
    global torch
    if torch is None:
        import torch as module

        torch = module
    return torch


def _select_dtype(device: str):
    t = _torch()
    if device == "cuda" and torch.cuda.is_bf16_supported():
        return torch.bfloat16
    return torch.float32


def _load_state(path: Path):
    from safetensors.torch import load_file

    return load_file(str(path), device="cpu")


def _to_rgb_float(image: np.ndarray):
    t = _torch()
    return t.from_numpy(image.astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0)


def _to_mask(image: np.ndarray):
    t = _torch()
    return t.from_numpy((image >= 127).astype(np.float32)).unsqueeze(0).unsqueeze(0)


def _to_uint8(tensor) -> np.ndarray:
    tensor = tensor.clamp(0.0, 1.0).mul(255.0).round().to(torch.uint8)
    return tensor.squeeze(0).permute(1, 2, 0).cpu().numpy()


def _symmetric_pad(array: np.ndarray, pad: tuple[tuple[int, int], ...]) -> np.ndarray:
    if all(a == 0 and b == 0 for a, b in pad):
        return array
    return np.pad(array, pad, mode="symmetric")


def _pad_to_modulo(image: np.ndarray, mask: np.ndarray, modulo: int):
    height, width = image.shape[:2]
    out_height = ((height + modulo - 1) // modulo) * modulo
    out_width = ((width + modulo - 1) // modulo) * modulo
    image_pad = ((0, out_height - height), (0, out_width - width), (0, 0))
    mask_pad = ((0, out_height - height), (0, out_width - width))
    return (
        _symmetric_pad(image, image_pad),
        _symmetric_pad(mask, mask_pad),
        height,
        width,
    )


class LamaGenerator:
    """FFCResNetGenerator, built lazily with the checkpoint's module indices."""

    def __init__(self, device: str, dtype):
        t = _torch()
        nn = t.nn

        class FFC(nn.Module):
            def __init__(self, in_channels, out_channels, kernel, stride, padding, ratio_gin, ratio_gout):
                super().__init__()
                in_cg = int(in_channels * ratio_gin)
                in_cl = in_channels - in_cg
                out_cg = int(out_channels * ratio_gout)
                out_cl = out_channels - out_cg
                self.convl2l = (
                    nn.Conv2d(in_cl, out_cl, kernel, stride, padding, bias=False, padding_mode="reflect")
                    if in_cl and out_cl
                    else None
                )
                self.convl2g = (
                    nn.Conv2d(in_cl, out_cg, kernel, stride, padding, bias=False, padding_mode="reflect")
                    if in_cl and out_cg
                    else None
                )
                self.convg2l = (
                    nn.Conv2d(in_cg, out_cl, kernel, stride, padding, bias=False, padding_mode="reflect")
                    if in_cg and out_cl
                    else None
                )
                self.convg2g = (
                    SpectralTransform(in_cg, out_cg, stride) if in_cg and out_cg else None
                )

            def forward(self, local, global_):
                local_out = self.convl2l(local) if self.convl2l is not None else None
                if self.convg2l is not None and global_ is not None:
                    other = self.convg2l(global_)
                    local_out = other if local_out is None else local_out + other
                global_out = self.convl2g(local) if self.convl2g is not None else None
                if self.convg2g is not None and global_ is not None:
                    other = self.convg2g(global_)
                    global_out = other if global_out is None else global_out + other
                return local_out, global_out

        class SpectralTransform(nn.Module):
            def __init__(self, in_channels, out_channels, stride):
                super().__init__()
                hidden = out_channels // 2
                self.stride = stride
                self.conv1 = nn.Sequential(
                    nn.Conv2d(in_channels, hidden, 1, bias=False),
                    nn.BatchNorm2d(hidden),
                )
                self.fu = FourierUnit(hidden, hidden)
                self.conv2 = nn.Conv2d(hidden, out_channels, 1, bias=False)

            def forward(self, x):
                if self.stride == 2:
                    x = torch.nn.functional.avg_pool2d(x, 2, 2)
                x = torch.nn.functional.relu(self.conv1(x))
                return self.conv2(x + self.fu(x))

        class FourierUnit(nn.Module):
            def __init__(self, in_channels, out_channels):
                super().__init__()
                self.conv_layer = nn.Conv2d(in_channels * 2, out_channels * 2, 1, bias=False)
                self.bn = nn.BatchNorm2d(out_channels * 2)

            def forward(self, x):
                batch, _, height, width = x.shape
                spectrum = torch.fft.rfftn(x.float(), dim=(-2, -1), norm="ortho")
                spectrum = torch.stack((spectrum.real, spectrum.imag), -1).permute(0, 1, 4, 2, 3)
                spectrum = spectrum.reshape(batch, -1, spectrum.shape[3], spectrum.shape[4])
                spectrum = torch.nn.functional.relu(self.bn(self.conv_layer(spectrum.to(x.dtype))))
                spectrum = spectrum.reshape(batch, -1, 2, spectrum.shape[2], spectrum.shape[3])
                spectrum = spectrum.permute(0, 1, 3, 4, 2).contiguous().float()
                complexed = torch.complex(spectrum[..., 0], spectrum[..., 1])
                return torch.fft.irfftn(complexed, s=(height, width), dim=(-2, -1), norm="ortho").to(
                    x.dtype
                )

        class FFCBnAct(nn.Module):
            def __init__(self, in_channels, out_channels, kernel, stride, padding, ratio_gin, ratio_gout):
                super().__init__()
                self.ffc = FFC(
                    in_channels, out_channels, kernel, stride, padding, ratio_gin, ratio_gout
                )
                local_channels = out_channels - int(out_channels * ratio_gout)
                global_channels = int(out_channels * ratio_gout)
                self.bn_l = nn.BatchNorm2d(local_channels) if ratio_gout != 1.0 else None
                self.bn_g = nn.BatchNorm2d(global_channels) if ratio_gout != 0.0 else None
                self.act_l = ratio_gout != 1.0
                self.act_g = ratio_gout != 0.0

            def forward(self, local, global_):
                local, global_ = self.ffc(local, global_)
                if self.bn_l is not None:
                    local = self.bn_l(local)
                    if self.act_l:
                        local = torch.relu(local)
                if self.bn_g is not None and global_ is not None:
                    global_ = self.bn_g(global_)
                    if self.act_g:
                        global_ = torch.relu(global_)
                return local, global_

        class FFCResnetBlock(nn.Module):
            def __init__(self, channels, ratio_gin, ratio_gout):
                super().__init__()
                self.conv1 = FFCBnAct(channels, channels, 3, 1, 1, ratio_gin, ratio_gout)
                self.conv2 = FFCBnAct(channels, channels, 3, 1, 1, ratio_gin, ratio_gout)

            def forward(self, local, global_):
                id_local = local
                id_global = global_
                local, global_ = self.conv1(local, global_)
                local, global_ = self.conv2(local, global_)
                local = local + id_local
                if global_ is not None:
                    global_ = global_ + id_global if id_global is not None else global_
                elif id_global is not None:
                    global_ = id_global
                return local, global_

        class Generator(nn.Module):
            def __init__(self):
                super().__init__()
                self.model = nn.ModuleDict()
                self.model["0"] = nn.Identity()
                self.model["1"] = FFCBnAct(4, 64, 7, 1, 0, 0.0, 0.0)
                for index in range(3):
                    multiplier = 1 << index
                    ratio_gout = 0.75 if index + 1 == 3 else 0.0
                    self.model[str(index + 2)] = FFCBnAct(
                        min(1024, 64 * multiplier),
                        min(1024, 64 * multiplier * 2),
                        3,
                        2,
                        1,
                        0.0,
                        ratio_gout,
                    )
                self.model["23"] = nn.Identity()
                for index in range(18):
                    self.model[str(5 + index)] = FFCResnetBlock(512, 0.75, 0.75)
                for band in range(3):
                    multiplier = 1 << (3 - band)
                    self.model[str(24 + band * 3)] = nn.ConvTranspose2d(
                        min(1024, 64 * multiplier),
                        min(1024, 64 * multiplier // 2),
                        3,
                        stride=2,
                        padding=1,
                        output_padding=1,
                        bias=True,
                    )
                    self.model[str(24 + band * 3 + 1)] = nn.BatchNorm2d(
                        min(1024, 64 * multiplier // 2)
                    )
                    self.model[str(24 + band * 3 + 2)] = nn.ReLU()
                self.model["33"] = nn.Identity()
                self.model["34"] = nn.Conv2d(64, 3, 7, bias=True)

            def forward(self, tensor):
                tensor = torch.nn.functional.pad(tensor, (3, 3, 3, 3), mode="reflect")
                local, global_ = self.model["1"](tensor, None)
                for index in range(2, 5):
                    local, global_ = self.model[str(index)](local, global_)
                for index in range(5, 23):
                    local, global_ = self.model[str(index)](local, global_)
                tensor = local if global_ is None else torch.cat((local, global_), 1)
                for index in (24, 27, 30):
                    tensor = self.model[str(index)](tensor)
                    tensor = torch.relu(self.model[str(index + 1)](tensor))
                tensor = self.model["34"](
                    torch.nn.functional.pad(tensor, (3, 3, 3, 3), mode="reflect")
                )
                return torch.sigmoid(tensor)

        self.generator = Generator().to(device=device, dtype=dtype).eval()

    def load(self, path: Path) -> None:
        state = _load_state(path)
        self.generator.load_state_dict(state, strict=True)

    def run(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        padded_image, padded_mask, height, width = _pad_to_modulo(image, mask, 8)
        device = next(self.generator.parameters()).device
        model_image = _to_rgb_float(padded_image).to(device=device, dtype=next(self.generator.parameters()).dtype)
        model_mask = _to_mask(padded_mask).to(device=device, dtype=model_image.dtype)
        with torch.inference_mode():
            predicted = self.generator(torch.cat((model_image * (1.0 - model_mask), model_mask), 1))
            result = predicted * model_mask + (1.0 - model_mask) * model_image
        result = _to_uint8(result[:, :, :height, :width].float())
        output = image.copy()
        selected = mask >= 127
        output[selected] = result[selected]
        return output


class AotGenerator:
    """BallonsTranslator AOT generator with scaled weight standardization."""

    def __init__(self, device: str, dtype):
        t = _torch()
        nn = t.nn

        class ScaledWSConv2d(nn.Conv2d):
            def __init__(self, in_channels, out_channels, kernel_size, stride=1, dilation=1, gain=True, eps=1e-4):
                super().__init__(
                    in_channels, out_channels, kernel_size, stride, 0, dilation, bias=True
                )
                self.gain = (
                    nn.Parameter(torch.ones(out_channels, 1, 1, 1, dtype=torch.float32))
                    if gain
                    else None
                )
                self.eps = eps

            def standardized(self):
                fan_in = float(np.prod(self.weight.shape[1:]))
                var, mean = torch.var_mean(self.weight, dim=(1, 2, 3), keepdim=True)
                scale = torch.rsqrt(
                    torch.maximum(var * fan_in, torch.tensor(self.eps, device=var.device, dtype=var.dtype))
                )
                if self.gain is not None:
                    scale = scale * self.gain.to(var.dtype)
                return self.weight * scale - mean * scale

            def forward(self, x):
                return torch.nn.functional.conv2d(
                    x, self.standardized(), self.bias, self.stride, self.padding, self.dilation
                )

        class ScaledWSTransposeConv2d(nn.ConvTranspose2d):
            def __init__(self, in_channels, out_channels, kernel_size, stride=1, gain=True, eps=1e-4):
                super().__init__(in_channels, out_channels, kernel_size, stride, (kernel_size - 1) // 2, bias=True)
                self.gain = (
                    nn.Parameter(torch.ones(in_channels, 1, 1, 1, dtype=torch.float32))
                    if gain
                    else None
                )
                self.eps = eps

            def standardized(self):
                fan_in = float(np.prod(self.weight.shape[1:]))
                var, mean = torch.var_mean(self.weight, dim=(1, 2, 3), keepdim=True)
                scale = torch.rsqrt(
                    torch.maximum(var * fan_in, torch.tensor(self.eps, device=var.device, dtype=var.dtype))
                )
                if self.gain is not None:
                    scale = scale * self.gain.to(var.dtype)
                return self.weight * scale - mean * scale

            def forward(self, x):
                return torch.nn.functional.conv_transpose2d(
                    x, self.standardized(), self.bias, self.stride, self.padding
                )

        def relu_nf(value):
            return torch.relu(value) * 1.7139588594436646

        class GatedWSConvPadded(nn.Module):
            def __init__(self, in_channels, out_channels, kernel, stride=1, dilation=1):
                super().__init__()
                self.padding = nn.ReflectionPad2d(((kernel - 1) * dilation) // 2)
                self.conv = ScaledWSConv2d(in_channels, out_channels, kernel, stride, dilation)
                self.conv_gate = ScaledWSConv2d(in_channels, out_channels, kernel, stride, dilation)

            def forward(self, x):
                x = self.padding(x)
                return self.conv(x) * torch.sigmoid(self.conv_gate(x)) * 1.8

        class GatedWSTransposeConvPadded(nn.Module):
            def __init__(self, in_channels, out_channels, kernel, stride=1):
                super().__init__()
                self.conv = ScaledWSTransposeConv2d(in_channels, out_channels, kernel, stride)
                self.conv_gate = ScaledWSTransposeConv2d(in_channels, out_channels, kernel, stride)

            def forward(self, x):
                return self.conv(x) * torch.sigmoid(self.conv_gate(x)) * 1.8

        class AotBlock(nn.Module):
            def __init__(self, channels):
                super().__init__()
                self._keys = []
                for index, rate in enumerate((2, 4, 8, 16)):
                    key = f"block{index:02d}"
                    setattr(
                        self,
                        key,
                        nn.Sequential(
                            nn.ReflectionPad2d(rate),
                            nn.Conv2d(channels, channels // 4, 3, dilation=rate),
                            nn.ReLU(True),
                        ),
                    )
                    self._keys.append(key)
                self.fuse = nn.Sequential(nn.ReflectionPad2d(1), nn.Conv2d(channels, channels, 3))
                self.gate = nn.Sequential(nn.ReflectionPad2d(1), nn.Conv2d(channels, channels, 3))

            def forward(self, x):
                fused = self.fuse(torch.cat([getattr(self, key)(x) for key in self._keys], 1))
                mean = x.mean((2, 3), keepdim=True)
                std = x.std((2, 3), keepdim=True) + 1e-9
                gate = torch.sigmoid(5 * (2 * (self.gate(x) - mean) / std - 1))
                return x * (1 - gate) + fused * gate

        class Generator(nn.Module):
            def __init__(self):
                super().__init__()
                self.head = nn.ModuleDict(
                    {
                        "0": GatedWSConvPadded(4, 32, 3),
                        "2": GatedWSConvPadded(32, 64, 4, stride=2),
                        "4": GatedWSConvPadded(64, 128, 4, stride=2),
                    }
                )
                self.body_conv = nn.ModuleDict({str(index): AotBlock(128) for index in range(10)})
                self.tail = nn.ModuleDict(
                    {
                        "0": GatedWSConvPadded(128, 128, 3),
                        "2": GatedWSConvPadded(128, 128, 3),
                        "4": GatedWSTransposeConvPadded(128, 64, 4, stride=2),
                        "6": GatedWSTransposeConvPadded(64, 32, 4, stride=2),
                        "8": GatedWSConvPadded(32, 3, 3),
                    }
                )

            def forward(self, image, mask):
                x = torch.cat((mask, image), 1)
                x = relu_nf(self.head["0"](x))
                x = relu_nf(self.head["2"](x))
                x = self.head["4"](x)
                for key in self.body_conv:
                    x = self.body_conv[key](x)
                x = relu_nf(self.tail["0"](x))
                x = relu_nf(self.tail["2"](x))
                x = relu_nf(self.tail["4"](x))
                x = relu_nf(self.tail["6"](x))
                return torch.clamp(self.tail["8"](x), -1, 1)

        self.generator = Generator().to(device=device, dtype=dtype).eval()

    def load(self, path: Path) -> None:
        state = _load_state(path)
        self.generator.load_state_dict(state, strict=True)

    def run(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        original = image
        height, width = image.shape[:2]
        scale = min(1.0, 2048.0 / max(height, width))
        if scale < 1.0:
            resized = (max(1, round(width * scale)), max(1, round(height * scale)))
            image = cv2.resize(image, resized, interpolation=cv2.INTER_LINEAR)
            mask = cv2.resize(mask, resized, interpolation=cv2.INTER_LINEAR)
        h, w = image.shape[:2]
        pad_bottom = max(0, 128 - h)
        pad_right = max(0, 128 - w)
        padded_image = _symmetric_pad(image, ((0, pad_bottom), (0, pad_right), (0, 0)))
        padded_mask = _symmetric_pad(mask, ((0, pad_bottom), (0, pad_right)))

        parameter = next(self.generator.parameters())
        device, dtype = parameter.device, parameter.dtype
        image_tensor = _to_rgb_float(padded_image).to(device=device, dtype=dtype) * 2.0 - 1.0
        mask_tensor = _to_mask(padded_mask).to(device=device, dtype=dtype)
        masked = image_tensor * (1.0 - mask_tensor)
        with torch.inference_mode():
            output = self.generator(masked, mask_tensor)
        output = output[:, :, :h, :w]
        output = ((output.float() + 1.0) * 127.5).round().clamp(0, 255).to(torch.uint8)
        output = output.squeeze(0).permute(1, 2, 0).cpu().numpy()
        if output.shape[:2] != original.shape[:2]:
            output = cv2.resize(
                output, (original.shape[1], original.shape[0]), interpolation=cv2.INTER_LINEAR
            )
        selected = mask >= 127
        if selected.shape != original.shape[:2]:
            selected = cv2.resize(
                (mask >= 127).astype(np.uint8),
                (original.shape[1], original.shape[0]),
                interpolation=cv2.INTER_NEAREST,
            ).astype(bool)
        result = original.copy()
        result[selected] = output[selected]
        return result


class TorchInpaintModel:
    def __init__(self, kind: str, weights: Path, device: str | None = None):
        from .config import device as default_device

        self.kind = kind
        self.weights = weights
        self.device = device or default_device()
        self.dtype = _select_dtype(self.device)
        self.model = LamaGenerator(self.device, self.dtype) if kind == "lama" else AotGenerator(
            self.device, self.dtype
        )
        self.model.load(weights)
        self._lock = threading.Lock()

    def run(self, image: np.ndarray, mask: np.ndarray, options: dict[str, Any] | None = None):
        del options
        with self._lock:
            return self.model.run(image, mask)
