"""RORem mixed and FLUX Klein models through a local stable-diffusion.cpp build.

FLUX.2/FLUX.3 run on the resident ``sd-server`` (see ``sd_server``) so their
weights stay in GPU memory between requests; RORem keeps the one-shot CLI. Both
paths keep the same crops, prompts and compositing. The CLI keeps Python free of
a compiled binding; it loads weights per invocation, not persistently.
"""

from __future__ import annotations

import math
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import config, pipeline, sd_server
from .download import FLUX2_FILES, FLUX3_FILES, ROREM_FILES, ensure_files, ensure_sd_cli

_lock = threading.RLock()


class InpaintRuntimeError(RuntimeError):
    pass


class SdCppModel:
    kind: str

    def __init__(self, kind: str):
        self.kind = kind

    def ensure_ready(self) -> None:
        if self._resident():
            ensure_files(self._files())
            return
        ensure_sd_cli()
        ensure_files(self._files())

    def _resident(self) -> bool:
        return self.kind in sd_server.SERVED and sd_server.available()

    def run(self, image: np.ndarray, mask: np.ndarray, options: dict[str, Any] | None = None):
        options = options or {}
        if self._resident():
            try:
                return self._run_resident(image, mask, options)
            except sd_server.SdServerError as exc:
                raise InpaintRuntimeError(str(exc)) from exc
        executable = ensure_sd_cli()
        files = ensure_files(self._files())
        with _lock:
            if self.kind == "rorem":
                return self._run_rorem(executable, files, image, mask, options)
            if self.kind == "flux3":
                return self._run_flux3(executable, files, image, mask, options)
            return self._run_flux2(executable, files, image, mask, options)

    def _run_resident(self, image, mask, options):
        with _lock:
            if self.kind == "flux3":
                return self._served_flux3(image, mask, options)
            return self._served_flux2(image, mask, options)

    def _files(self):
        return {
            "rorem": ROREM_FILES,
            "flux2": FLUX2_FILES,
            "flux3": FLUX3_FILES,
        }[self.kind]

    def _run_rorem(self, executable, files, image, mask, options):
        marker, unet, vae, clip_l, clip_g = files
        resolution = int(options.get("resolution") or 512)
        if resolution not in (512, 1024):
            raise InpaintRuntimeError("RORem resolution must be 512 or 1024")
        resized = cv2.resize(image, (resolution, resolution), interpolation=cv2.INTER_LANCZOS4)
        resized_mask = cv2.resize(mask, (resolution, resolution), interpolation=cv2.INTER_NEAREST)
        args = [
            "-m", str(marker),
            "--diffusion-model", str(unet),
            "--vae", str(vae),
            "--clip_l", str(clip_l),
            "--clip_g", str(clip_g),
            "--init-img", "{image}",
            "--mask", "{mask}",
            "--width", str(resolution),
            "--height", str(resolution),
            "--steps", str(int(options.get("steps") or 30)),
            "--cfg-scale", str(float(options.get("guidanceScale") or 8.0)),
            "--strength", str(float(options.get("strength") or 0.999)),
            "--sampling-method", "euler",
            "--scheduler", "discrete",
            "--seed", str(int(options.get("seed") if options.get("seed") is not None else -1)),
        ]
        generated = self._execute(executable, args, resized, resized_mask, options)
        generated = cv2.resize(
            generated, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_LANCZOS4
        )
        result = image.copy()
        selected = mask >= 127
        result[selected] = generated[selected]
        return result

    def _run_flux2(self, executable, files, image, mask, options):
        transformer, vae, text_encoder = files
        height, width = image.shape[:2]
        model_width = max(64, (width // 16) * 16)
        model_height = max(64, (height // 16) * 16)
        resized = cv2.resize(image, (model_width, model_height), interpolation=cv2.INTER_LANCZOS4)
        resized_mask = cv2.resize(mask, (model_width, model_height), interpolation=cv2.INTER_NEAREST)
        steps = int(options.get("steps") or config.FLUX2_STEPS)
        strength = float(options.get("strength") or 0.8)
        if strength < 1.0:
            effective = steps - math.floor(steps * (1.0 - strength))
            strength = math.nextafter(effective / steps, 0.0)
        args = [
            "--diffusion-model", str(transformer),
            "--vae", str(vae),
            "--vae-format", "flux2",
            "--llm", str(text_encoder),
            "--init-img", "{image}",
            "--mask", "{mask}",
            "--ref-image", "{image}",
            "--ref-image-args", "resize_before_vae=0",
            "--prompt", str(options.get("prompt") or config.DEFAULT_FLUX_PROMPT),
            "--width", str(model_width),
            "--height", str(model_height),
            "--steps", str(steps),
            "--cfg-scale", str(float(options.get("guidanceScale") or 1.0)),
            "--strength", str(strength),
            "--sampling-method", "euler",
            "--scheduler", "flux2",
            "--offload-to-cpu",
            "--seed", str(int(options.get("seed") if options.get("seed") is not None else -1)),
        ]
        generated = self._execute(executable, args, resized, resized_mask, options)
        generated = cv2.resize(
            generated, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_LANCZOS4
        )
        result = image.copy()
        selected = mask >= 127
        result[selected] = generated[selected]
        return result

    @staticmethod
    def _check_flux3(options):
        if options.get("strength") not in (None, 1, 1.0):
            raise ValueError("FLUX.3 AnyPaint requires full denoising (strength 1)")
        if options.get("guidanceScale") not in (None, 1, 1.0):
            raise ValueError("FLUX.3 AnyPaint requires CFG 1")

    def _flux3_scene(self, crop, options) -> str:
        """Instruction plus scene text, optionally expanded by the upsampler."""
        prompt = str(options.get("prompt") or config.DEFAULT_FLUX3_PROMPT).replace("\x00", "")
        if options.get("upsamplePrompt", False):
            from .upsample import upsample

            pipeline.report_progress("expanding prompt")
            try:
                prompt = upsample(crop.source, prompt, float(options.get("timeout") or 1800))
            except (RuntimeError, OSError, ValueError) as exc:
                raise InpaintRuntimeError(f"FLUX.3 prompt upsampling failed: {exc}") from exc
            finally:
                pipeline.report_progress("")
        return f"{config.FLUX3_INSTRUCTION} Scene: {prompt}"

    def _served_flux3(self, image, mask, options):
        from . import flux3

        self._check_flux3(options)
        crop = flux3.prepare(image, mask)
        if crop is None:
            return image.copy()
        prompt = self._flux3_scene(crop, options)
        generated = sd_server.generate("flux3", crop.reference, None, prompt, options)
        return flux3.composite(image, crop, generated)

    def _served_flux2(self, image, mask, options):
        height, width = image.shape[:2]
        model_width = max(64, (width // 16) * 16)
        model_height = max(64, (height // 16) * 16)
        resized = cv2.resize(image, (model_width, model_height), interpolation=cv2.INTER_LANCZOS4)
        resized_mask = cv2.resize(mask, (model_width, model_height), interpolation=cv2.INTER_NEAREST)
        prompt = str(options.get("prompt") or config.DEFAULT_FLUX_PROMPT).replace("\x00", "")
        generated = sd_server.generate("flux2", resized, resized_mask, prompt, options)
        generated = cv2.resize(
            generated, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_LANCZOS4
        )
        result = image.copy()
        selected = mask >= 127
        result[selected] = generated[selected]
        return result

    def _run_flux3(self, executable, files, image, mask, options):
        from . import flux3

        self._check_flux3(options)
        crop = flux3.prepare(image, mask)
        if crop is None:
            return image.copy()
        prompt = self._flux3_scene(crop, options)
        transformer, vae, text_encoder, lora = files
        prompt = f"{prompt} <lora:{lora.stem}:{config.FLUX3_LORA_STRENGTH}>"
        options = {**options, "prompt": prompt}
        model_height, model_width = crop.reference.shape[:2]
        args = [
            "--diffusion-model", str(transformer),
            "--vae", str(vae),
            "--vae-format", "flux2",
            "--llm", str(text_encoder),
            "--lora-model-dir", str(lora.parent),
            "--lora-apply-mode", "at_runtime",
            "--ref-image", "{image}",
            "--ref-image-args", "resize_before_vae=0",
            "--prompt", prompt,
            "--width", str(model_width),
            "--height", str(model_height),
            "--steps", str(int(options.get("steps") or config.FLUX3_STEPS)),
            "--cfg-scale", "1.0",
            "--sampling-method", "euler",
            "--scheduler", "simple",
            "--flow-shift", str(config.FLUX3_FLOW_SHIFT),
            "--offload-to-cpu",
            "--seed", str(int(options.get("seed") if options.get("seed") is not None else -1)),
        ]
        generated = self._execute(
            executable, args, crop.reference,
            np.zeros(crop.reference.shape[:2], dtype=np.uint8), options,
        )
        return flux3.composite(image, crop, generated)

    def _execute(self, executable: Path, args, image, mask, options) -> np.ndarray:
        prompt = str(options.get("prompt") or "").replace("\x00", "")
        negative = str(options.get("negativePrompt") or "").replace("\x00", "")
        timeout = float(options.get("timeout") or 1800)
        if not prompt:
            prompt = {
                "rorem": config.DEFAULT_ROREM_PROMPT,
                "flux2": config.DEFAULT_FLUX_PROMPT,
                "flux3": config.DEFAULT_FLUX3_PROMPT,
            }[self.kind]
        if "--prompt" in args:
            args[args.index("--prompt") + 1] = prompt
        else:
            args.extend(["--prompt", prompt])
        if not negative and self.kind == "rorem":
            negative = config.DEFAULT_ROREM_NEGATIVE
        if negative:
            args.extend(["--negative-prompt", negative])

        with tempfile.TemporaryDirectory(prefix="inpaint-") as directory:
            root = Path(directory)
            image_path = root / "image.png"
            mask_path = root / "mask.png"
            output_path = root / "output.png"
            cv2.imwrite(str(image_path), cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
            cv2.imwrite(str(mask_path), np.where(mask >= 127, 255, 0).astype(np.uint8))
            command = [arg.replace("{image}", str(image_path)).replace("{mask}", str(mask_path)) for arg in args]
            command.extend(["--output", str(output_path), "--log-level", "warn"])
            try:
                with _lock:
                    completed = subprocess.run(
                        [str(executable), *command],
                        cwd=str(executable.parent),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout,
                        check=False,
                    )
            except subprocess.TimeoutExpired as exc:
                raise InpaintRuntimeError(
                    f"stable-diffusion.cpp did not finish within {timeout:.0f}s"
                ) from exc
            if completed.returncode != 0 or not output_path.is_file():
                detail = (completed.stderr or completed.stdout or "").strip()
                if len(detail) > 2000:
                    detail = detail[-2000:]
                raise InpaintRuntimeError(
                    f"stable-diffusion.cpp failed ({completed.returncode}): {detail or 'no output'}"
                )
            generated = cv2.imread(str(output_path), cv2.IMREAD_COLOR)
            if generated is None:
                raise InpaintRuntimeError("stable-diffusion.cpp produced an unreadable image")
            return cv2.cvtColor(generated, cv2.COLOR_BGR2RGB)


def has_sd_cli() -> bool:
    return config.sd_cli_path() is not None


def locate_sd_cli() -> Path | None:
    return config.sd_cli_path()
