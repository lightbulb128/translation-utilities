#!/usr/bin/env python3
"""Match image colors with per-channel histogram transforms.

Usage:
    python color_matcher.py match SOURCE REFERENCE [-o DESCRIPTOR]
    python color_matcher.py apply IMAGE DESCRIPTOR [-o OUTPUT]

``match`` builds a portable JSON descriptor that maps SOURCE colors toward
REFERENCE colors. ``apply`` applies that descriptor to an image. By default the
descriptor is written next to SOURCE as ``<stem>.color.json`` and the
transformed image is written next to IMAGE as ``<stem>.transformed<ext>``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

SCHEMA = "color-matcher/1"
DEFAULT_BINS = 256
DEFAULT_KNOTS = 65
DEFAULT_MAX_SAMPLES = 1_000_000
DEFAULT_STRENGTH = 1.0
DEFAULT_QUALITY = 95
MAX_SLOPE = 16.0
TILE_SIZE = 1024

SPACES = ("rgb", "lab", "ycbcr")
AUTO_SPACES = ("rgb", "lab", "ycbcr")

_RGB_TO_XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float64,
)
_XYZ_TO_RGB = np.array(
    [
        [3.2404542, -1.5371385, -0.4985314],
        [-0.9692660, 1.8760108, 0.0415560],
        [0.0556434, -0.2040259, 1.0572252],
    ],
    dtype=np.float64,
)
_WHITE = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)
_LAB_DELTA = 6.0 / 29.0
_LAB_DELTA3 = _LAB_DELTA**3
_LAB_SLOPE = 1.0 / (3.0 * _LAB_DELTA**2)
_LAB_OFFSET = 4.0 / 29.0


class ColorMatcherError(Exception):
    """Raised for invalid input, descriptors, or output paths."""


def _channel_specs(space: str) -> list[dict[str, Any]]:
    if space == "rgb":
        return [
            {"name": "R", "domain": [0.0, 1.0]},
            {"name": "G", "domain": [0.0, 1.0]},
            {"name": "B", "domain": [0.0, 1.0]},
        ]
    if space == "lab":
        return [
            {"name": "L", "domain": [0.0, 100.0]},
            {"name": "a", "domain": [-128.0, 127.0]},
            {"name": "b", "domain": [-128.0, 127.0]},
        ]
    if space == "ycbcr":
        return [
            {"name": "Y", "domain": [0.0, 1.0]},
            {"name": "Cb", "domain": [-0.5, 0.5]},
            {"name": "Cr", "domain": [-0.5, 0.5]},
        ]
    raise ColorMatcherError(f"unsupported color space: {space}")


def _srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(rgb: np.ndarray) -> np.ndarray:
    return np.where(
        rgb <= 0.0031308,
        rgb * 12.92,
        1.055 * np.power(np.maximum(rgb, 0.0), 1.0 / 2.4) - 0.055,
    )


def _rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    linear = _srgb_to_linear(rgb)
    xyz = (linear @ _RGB_TO_XYZ.T) / _WHITE
    f = np.where(
        xyz > _LAB_DELTA3,
        np.cbrt(xyz),
        xyz * _LAB_SLOPE + _LAB_OFFSET,
    )
    lightness = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack((lightness, a, b), axis=-1)


def _lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    lightness = lab[..., 0]
    a = lab[..., 1]
    b = lab[..., 2]
    fy = (lightness + 16.0) / 116.0
    fx = fy + a / 500.0
    fz = fy - b / 200.0
    f = np.stack((fx, fy, fz), axis=-1)
    xyz = np.where(
        f > _LAB_DELTA,
        f**3,
        3.0 * _LAB_DELTA**2 * (f - _LAB_OFFSET),
    )
    linear = (xyz * _WHITE) @ _XYZ_TO_RGB.T
    return _linear_to_srgb(linear)


def _rgb_to_ycbcr(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = (b - y) / 1.772
    cr = (r - y) / 1.402
    return np.stack((y, cb, cr), axis=-1)


def _ycbcr_to_rgb(ycbcr: np.ndarray) -> np.ndarray:
    y, cb, cr = ycbcr[..., 0], ycbcr[..., 1], ycbcr[..., 2]
    r = y + 1.402 * cr
    b = y + 1.772 * cb
    g = (y - 0.299 * r - 0.114 * b) / 0.587
    return np.stack((r, g, b), axis=-1)


def _convert_rgb_to_space(rgb: np.ndarray, space: str) -> np.ndarray:
    if space == "rgb":
        return rgb
    if space == "lab":
        return _rgb_to_lab(rgb)
    if space == "ycbcr":
        return _rgb_to_ycbcr(rgb)
    raise ColorMatcherError(f"unsupported color space: {space}")


def _convert_space_to_rgb(values: np.ndarray, space: str) -> np.ndarray:
    if space == "rgb":
        return values
    if space == "lab":
        return _lab_to_rgb(values)
    if space == "ycbcr":
        return _ycbcr_to_rgb(values)
    raise ColorMatcherError(f"unsupported color space: {space}")


def _histogram_cdf(
    values: np.ndarray, lo: float, hi: float, bins: int
) -> tuple[np.ndarray, np.ndarray]:
    hist, edges = np.histogram(values, bins=bins, range=(lo, hi))
    total = float(hist.sum())
    if total <= 0.0:
        raise ColorMatcherError("cannot build a histogram from an empty channel")
    cdf = np.concatenate(([0.0], np.cumsum(hist, dtype=np.float64))) / total
    return cdf, edges


def _cdf_distance(cdf_a: np.ndarray, cdf_b: np.ndarray) -> float:
    return float(np.mean(np.abs(cdf_a - cdf_b)))


def _inverse_cdf(u: np.ndarray, cdf: np.ndarray, edges: np.ndarray) -> np.ndarray:
    occupied = np.flatnonzero(np.diff(cdf) > 0.0)
    indices = np.searchsorted(cdf, u, side="right") - 1
    indices = np.clip(indices, occupied[0], occupied[-1])
    fraction = (u - cdf[indices]) / (cdf[indices + 1] - cdf[indices])
    return edges[indices] + np.clip(fraction, 0.0, 1.0) * (
        edges[indices + 1] - edges[indices]
    )


def _limit_slope(x: np.ndarray, y: np.ndarray, max_slope: float) -> np.ndarray:
    out = y.copy()
    for index in range(1, len(out)):
        dx = x[index] - x[index - 1]
        dy = out[index] - out[index - 1]
        if dy < 0.0:
            out[index] = out[index - 1]
        else:
            max_dy = max_slope * dx
            if dy > max_dy:
                out[index] = out[index - 1] + max_dy
    return out


def _build_lut(
    src: np.ndarray,
    ref: np.ndarray,
    lo: float,
    hi: float,
    bins: int,
    knots: int,
    strength: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    cdf_src, edges_src = _histogram_cdf(src, lo, hi, bins)
    cdf_ref, edges_ref = _histogram_cdf(ref, lo, hi, bins)
    x = np.linspace(lo, hi, knots, dtype=np.float64)
    u = np.interp(x, edges_src, cdf_src)
    y = _inverse_cdf(u, cdf_ref, edges_ref)
    y = (1.0 - strength) * x + strength * y
    y = np.clip(y, lo, hi)
    y = np.maximum.accumulate(y)
    y = _limit_slope(x, y, MAX_SLOPE)
    y = np.clip(y, lo, hi)
    return x, y, cdf_src, cdf_ref


def _match_space(
    src_rgb: np.ndarray,
    ref_rgb: np.ndarray,
    space: str,
    bins: int,
    knots: int,
    strength: float,
) -> tuple[list[dict[str, Any]], float, float]:
    src_values = _convert_rgb_to_space(src_rgb, space)
    ref_values = _convert_rgb_to_space(ref_rgb, space)
    specs = _channel_specs(space)
    channels: list[dict[str, Any]] = []
    before_dists: list[float] = []
    after_dists: list[float] = []
    for index, spec in enumerate(specs):
        lo, hi = spec["domain"]
        src_ch = np.clip(src_values[..., index], lo, hi)
        ref_ch = np.clip(ref_values[..., index], lo, hi)
        x, y, cdf_src, cdf_ref = _build_lut(
            src_ch, ref_ch, lo, hi, bins, knots, strength
        )
        before_dists.append(_cdf_distance(cdf_src, cdf_ref))
        transformed = np.interp(src_ch, x, y)
        cdf_after, _ = _histogram_cdf(transformed, lo, hi, bins)
        after_dists.append(_cdf_distance(cdf_after, cdf_ref))
        channels.append(
            {
                "name": spec["name"],
                "domain": [lo, hi],
                "input": x.tolist(),
                "output": y.tolist(),
            }
        )
    return channels, float(np.mean(before_dists)), float(np.mean(after_dists))


def _load_image_for_matching(
    path: Path, max_samples: int
) -> tuple[np.ndarray, dict[str, Any]]:
    if not path.is_file():
        raise ColorMatcherError(f"image not found: {path}")
    with Image.open(path) as opened:
        original_width, original_height = opened.size
        original_mode = opened.mode
        if original_width * original_height > max_samples:
            scale = math.sqrt(max_samples / float(original_width * original_height))
            draft_size = (
                max(1, int(round(original_width * scale))),
                max(1, int(round(original_height * scale))),
            )
            if opened.format == "JPEG":
                opened.draft("RGB", draft_size)
        image = ImageOps.exif_transpose(opened)
        width, height = image.size
        target_size = None
        if width * height > max_samples:
            scale = math.sqrt(max_samples / float(width * height))
            target_width = max(1, min(int(width * scale), max_samples))
            target_height = max(1, min(int(height * scale), max_samples // target_width))
            target_size = (target_width, target_height)
        rgba = image.convert("RGBA")
        if target_size is not None and rgba.size != target_size:
            rgba = rgba.resize(target_size, Image.Resampling.BILINEAR)
        array = np.asarray(rgba, dtype=np.float64) / 255.0
        rgb = array[..., :3]
        alpha = array[..., 3]
        mask = alpha > 0.0
        if not np.any(mask):
            raise ColorMatcherError(f"image has no visible pixels: {path}")
        meta = {
            "name": path.name,
            "width": original_width,
            "height": original_height,
            "mode": original_mode,
        }
        return rgb[mask], meta


def _prepare_descriptor(
    data: Any,
) -> tuple[str, list[tuple[np.ndarray, np.ndarray]]]:
    if not isinstance(data, dict):
        raise ColorMatcherError("descriptor must be a JSON object")
    if data.get("schema") != SCHEMA:
        raise ColorMatcherError(
            f"unsupported descriptor schema: {data.get('schema')!r}"
        )
    space = data.get("color_space")
    if space not in SPACES:
        raise ColorMatcherError(f"unsupported color space in descriptor: {space!r}")
    channels = data.get("channels")
    specs = _channel_specs(space)
    if not isinstance(channels, list) or len(channels) != len(specs):
        raise ColorMatcherError(
            f"descriptor must have {len(specs)} channels for {space}"
        )
    luts: list[tuple[np.ndarray, np.ndarray]] = []
    for channel, spec in zip(channels, specs):
        if not isinstance(channel, dict):
            raise ColorMatcherError("descriptor channel must be an object")
        if channel.get("name") != spec["name"]:
            raise ColorMatcherError(
                f"expected channel {spec['name']!r}, got {channel.get('name')!r}"
            )
        domain = channel.get("domain")
        if not (isinstance(domain, list) and len(domain) == 2):
            raise ColorMatcherError(f"channel {spec['name']} has an invalid domain")
        try:
            lo, hi = float(domain[0]), float(domain[1])
        except (TypeError, ValueError) as error:
            raise ColorMatcherError(
                f"channel {spec['name']} has an invalid domain"
            ) from error
        if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
            raise ColorMatcherError(f"channel {spec['name']} has an invalid domain")
        expected_lo, expected_hi = spec["domain"]
        if not (
            math.isclose(lo, expected_lo, abs_tol=1e-6)
            and math.isclose(hi, expected_hi, abs_tol=1e-6)
        ):
            raise ColorMatcherError(
                f"channel {spec['name']} domain does not match {space}"
            )
        input_values = channel.get("input")
        output_values = channel.get("output")
        if not (isinstance(input_values, list) and isinstance(output_values, list)):
            raise ColorMatcherError(
                f"channel {spec['name']} must have input and output lists"
            )
        if len(input_values) != len(output_values) or len(input_values) < 2:
            raise ColorMatcherError(
                f"channel {spec['name']} must have matching input/output lists "
                "with at least 2 knots"
            )
        try:
            x = np.asarray(input_values, dtype=np.float64)
            y = np.asarray(output_values, dtype=np.float64)
        except (TypeError, ValueError) as error:
            raise ColorMatcherError(
                f"channel {spec['name']} has non-numeric knots"
            ) from error
        if x.ndim != 1 or y.ndim != 1:
            raise ColorMatcherError(f"channel {spec['name']} knots must be flat lists")
        if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
            raise ColorMatcherError(f"channel {spec['name']} has non-finite knots")
        if not np.all(np.diff(x) > 0.0):
            raise ColorMatcherError(
                f"channel {spec['name']} input knots must be strictly increasing"
            )
        if not np.all(np.diff(y) >= 0.0):
            raise ColorMatcherError(
                f"channel {spec['name']} output knots must be non-decreasing"
            )
        if x[0] < lo - 1e-6 or x[-1] > hi + 1e-6:
            raise ColorMatcherError(
                f"channel {spec['name']} input knots are outside the domain"
            )
        if y[0] < lo - 1e-6 or y[-1] > hi + 1e-6:
            raise ColorMatcherError(
                f"channel {spec['name']} output knots are outside the domain"
            )
        luts.append((x, y))
    strength = data.get("strength")
    if strength is not None:
        try:
            strength_value = float(strength)
        except (TypeError, ValueError) as error:
            raise ColorMatcherError("descriptor strength must be a number") from error
        if not (math.isfinite(strength_value) and 0.0 <= strength_value <= 1.0):
            raise ColorMatcherError("descriptor strength must be between 0 and 1")
    alpha = data.get("alpha")
    if alpha is not None and alpha != "preserve":
        raise ColorMatcherError(f"unsupported alpha mode in descriptor: {alpha!r}")
    return space, luts


def _apply_lut(values: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.interp(values, x, y)


def _apply_descriptor_to_rgb(
    rgb: np.ndarray,
    space: str,
    luts: list[tuple[np.ndarray, np.ndarray]],
) -> np.ndarray:
    values = _convert_rgb_to_space(rgb, space)
    values = np.array(values, dtype=np.float64, copy=True)
    for index, (x, y) in enumerate(luts):
        values[..., index] = _apply_lut(values[..., index], x, y)
    rgb_out = _convert_space_to_rgb(values, space)
    return np.clip(rgb_out, 0.0, 1.0)


def _prepare_apply_image(image: Image.Image) -> tuple[Image.Image, str]:
    original_mode = image.mode
    has_alpha = original_mode in ("RGBA", "LA", "PA") or (
        "transparency" in image.info
    )
    if has_alpha:
        output_mode = "LA" if original_mode == "LA" else "RGBA"
        work = image if original_mode == "RGBA" else image.convert("RGBA")
    elif original_mode in ("L", "1"):
        output_mode = "L"
        work = image.convert("RGB")
    else:
        output_mode = "RGB"
        work = image if original_mode == "RGB" else image.convert("RGB")
    return work, output_mode


def _transform_image(
    work: Image.Image,
    output_mode: str,
    space: str,
    luts: list[tuple[np.ndarray, np.ndarray]],
) -> Image.Image:
    width, height = work.size
    output = Image.new(output_mode, (width, height))
    for y0 in range(0, height, TILE_SIZE):
        y1 = min(y0 + TILE_SIZE, height)
        for x0 in range(0, width, TILE_SIZE):
            x1 = min(x0 + TILE_SIZE, width)
            tile = work.crop((x0, y0, x1, y1))
            array = np.asarray(tile, dtype=np.float64) / 255.0
            if work.mode == "RGBA":
                rgb = array[..., :3]
                alpha = array[..., 3]
            else:
                rgb = array
                alpha = None
            rgb_out = _apply_descriptor_to_rgb(rgb, space, luts)
            rgb_u8 = np.clip(np.rint(rgb_out * 255.0), 0, 255).astype(np.uint8)
            if output_mode == "RGBA":
                alpha_u8 = np.clip(np.rint(alpha * 255.0), 0, 255).astype(np.uint8)
                tile_out = np.dstack((rgb_u8, alpha_u8))
                output.paste(Image.fromarray(tile_out), (x0, y0))
            elif output_mode == "LA":
                luma = (
                    0.299 * rgb_u8[..., 0]
                    + 0.587 * rgb_u8[..., 1]
                    + 0.114 * rgb_u8[..., 2]
                )
                luma_u8 = np.clip(np.rint(luma), 0, 255).astype(np.uint8)
                alpha_u8 = np.clip(np.rint(alpha * 255.0), 0, 255).astype(np.uint8)
                tile_out = np.dstack((luma_u8, alpha_u8))
                output.paste(Image.fromarray(tile_out), (x0, y0))
            elif output_mode == "L":
                luma = (
                    0.299 * rgb_u8[..., 0]
                    + 0.587 * rgb_u8[..., 1]
                    + 0.114 * rgb_u8[..., 2]
                )
                luma_u8 = np.clip(np.rint(luma), 0, 255).astype(np.uint8)
                output.paste(Image.fromarray(luma_u8), (x0, y0))
            else:
                output.paste(Image.fromarray(rgb_u8), (x0, y0))
    return output


def _flatten_alpha(image: Image.Image) -> Image.Image:
    rgba = image.convert("RGBA")
    background = Image.new("RGB", rgba.size, (255, 255, 255))
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background


def _save_image(
    image: Image.Image,
    output_path: Path,
    original_format: str | None,
    quality: int,
    icc_profile: bytes | None,
    dpi: tuple[float, float] | None,
) -> None:
    suffix = output_path.suffix.lower()
    if suffix:
        fmt = Image.registered_extensions().get(suffix)
        if fmt is None:
            raise ColorMatcherError(f"unsupported output extension: {suffix}")
    else:
        fmt = original_format
        if fmt is None:
            raise ColorMatcherError(
                "cannot determine output format; use a file extension"
            )
    if fmt == "JPEG" and image.mode in ("RGBA", "LA"):
        image = _flatten_alpha(image)
    params: dict[str, Any] = {}
    if icc_profile and fmt in ("JPEG", "PNG", "WEBP", "TIFF"):
        params["icc_profile"] = icc_profile
    if dpi and fmt in ("JPEG", "PNG", "TIFF"):
        params["dpi"] = dpi
    if fmt == "JPEG":
        params["quality"] = quality
        params["subsampling"] = 0
    elif fmt == "WEBP":
        params["quality"] = quality
    elif fmt == "PNG":
        params["compress_level"] = 6
    image.save(output_path, format=fmt, **params)


def _apply_image(
    image_path: Path,
    output_path: Path,
    space: str,
    luts: list[tuple[np.ndarray, np.ndarray]],
    quality: int,
) -> None:
    if not image_path.is_file():
        raise ColorMatcherError(f"image not found: {image_path}")
    with Image.open(image_path) as opened:
        original_format = opened.format
        icc_profile = opened.info.get("icc_profile")
        dpi = opened.info.get("dpi")
        image = ImageOps.exif_transpose(opened)
        work, output_mode = _prepare_apply_image(image)
        transformed = _transform_image(work, output_mode, space, luts)
        _save_image(
            transformed,
            output_path,
            original_format,
            quality,
            icc_profile,
            dpi,
        )


def _match_images(
    source_path: Path,
    reference_path: Path,
    space: str,
    bins: int,
    knots: int,
    strength: float,
    max_samples: int,
) -> dict[str, Any]:
    source_rgb, source_meta = _load_image_for_matching(source_path, max_samples)
    reference_rgb, reference_meta = _load_image_for_matching(
        reference_path, max_samples
    )
    if space == "auto":
        best: tuple[str, list[dict[str, Any]], float, float] | None = None
        for candidate in AUTO_SPACES:
            channels, before, after = _match_space(
                source_rgb, reference_rgb, candidate, bins, knots, strength
            )
            if best is None or after < best[3]:
                best = (candidate, channels, before, after)
        assert best is not None
        selected_space, channels, before, after = best
    else:
        selected_space = space
        channels, before, after = _match_space(
            source_rgb, reference_rgb, selected_space, bins, knots, strength
        )
    return {
        "schema": SCHEMA,
        "color_space": selected_space,
        "channels": channels,
        "strength": strength,
        "alpha": "preserve",
        "source": source_meta,
        "reference": reference_meta,
        "stats": {
            "samples": int(len(source_rgb)),
            "bins": bins,
            "cdf_distance_before": round(before, 6),
            "cdf_distance_after": round(after, 6),
        },
    }


def _check_output_path(path: Path, overwrite: bool) -> None:
    if path.is_dir():
        raise ColorMatcherError(f"output path is a directory: {path}")
    if not path.parent.exists():
        raise ColorMatcherError(f"output directory does not exist: {path.parent}")
    if path.exists() and not overwrite:
        raise ColorMatcherError(
            f"output already exists: {path} (use --overwrite to replace it)"
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="color_matcher.py",
        description="Match image colors with per-channel histogram transforms.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    match_parser = subparsers.add_parser(
        "match", help="build a color transform descriptor"
    )
    match_parser.add_argument("source", type=Path, help="image to transform")
    match_parser.add_argument(
        "reference", type=Path, help="image whose colors to match"
    )
    match_parser.add_argument(
        "-o", "--output", type=Path, help="descriptor path, or - for stdout"
    )
    match_parser.add_argument(
        "--space",
        choices=("auto",) + SPACES,
        default="lab",
        help="color space (default: lab)",
    )
    match_parser.add_argument(
        "--bins",
        type=int,
        default=DEFAULT_BINS,
        help=f"histogram bins (default: {DEFAULT_BINS})",
    )
    match_parser.add_argument(
        "--knots",
        type=int,
        default=DEFAULT_KNOTS,
        help=f"LUT knots (default: {DEFAULT_KNOTS})",
    )
    match_parser.add_argument(
        "--strength",
        type=float,
        default=DEFAULT_STRENGTH,
        help=f"transform strength 0..1 (default: {DEFAULT_STRENGTH})",
    )
    match_parser.add_argument(
        "--max-samples",
        type=int,
        default=DEFAULT_MAX_SAMPLES,
        help=f"maximum pixels sampled per image (default: {DEFAULT_MAX_SAMPLES})",
    )
    match_parser.add_argument(
        "--overwrite", action="store_true", help="replace an existing descriptor"
    )

    apply_parser = subparsers.add_parser(
        "apply", help="apply a color transform descriptor"
    )
    apply_parser.add_argument("image", type=Path, help="image to transform")
    apply_parser.add_argument("descriptor", type=Path, help="descriptor JSON file")
    apply_parser.add_argument("output_image", type=Path, nargs="?", help="output image path")
    apply_parser.add_argument("-o", "--output", type=Path, help="output image path")
    apply_parser.add_argument(
        "--overwrite", action="store_true", help="replace an existing output image"
    )
    apply_parser.add_argument(
        "--quality",
        type=int,
        default=DEFAULT_QUALITY,
        help=f"JPEG/WebP quality (default: {DEFAULT_QUALITY})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "match":
            if args.bins < 2:
                raise ColorMatcherError("--bins must be at least 2")
            if args.knots < 2:
                raise ColorMatcherError("--knots must be at least 2")
            if args.max_samples < 1:
                raise ColorMatcherError("--max-samples must be at least 1")
            if not (0.0 <= args.strength <= 1.0):
                raise ColorMatcherError("--strength must be between 0 and 1")
            output_is_stdout = args.output is not None and str(args.output) == "-"
            if args.output is None:
                output_path = args.source.with_name(args.source.stem + ".color.json")
            elif output_is_stdout:
                output_path = None
            else:
                output_path = args.output
            if output_path is not None:
                if output_path.resolve() in (args.source.resolve(), args.reference.resolve()):
                    raise ColorMatcherError("descriptor path must not overwrite an input image")
                _check_output_path(output_path, args.overwrite)
            descriptor = _match_images(
                args.source,
                args.reference,
                args.space,
                args.bins,
                args.knots,
                args.strength,
                args.max_samples,
            )
            text = json.dumps(descriptor, indent=2) + "\n"
            stats = descriptor["stats"]
            summary = (
                f"color space: {descriptor['color_space']}, "
                f"CDF distance: {stats['cdf_distance_before']:.4f} -> "
                f"{stats['cdf_distance_after']:.4f}"
            )
            if output_path is None:
                sys.stdout.write(text)
                print(summary, file=sys.stderr)
            else:
                output_path.write_text(text, encoding="utf-8")
                print(f"wrote {output_path}")
                print(summary)
            return 0
        if args.command == "apply":
            if not (1 <= args.quality <= 100):
                raise ColorMatcherError("--quality must be between 1 and 100")
            if args.output is not None and args.output_image is not None:
                raise ColorMatcherError("specify the output path only once")
            args.output = args.output if args.output is not None else args.output_image
            if args.output is not None and str(args.output) == "-":
                raise ColorMatcherError("cannot write an image to stdout")
            if args.output is None:
                output_path = args.image.with_name(
                    f"{args.image.stem}.transformed{args.image.suffix}"
                )
            else:
                output_path = args.output
            if output_path.resolve() in (args.image.resolve(), args.descriptor.resolve()):
                raise ColorMatcherError("output path must not overwrite an input")
            _check_output_path(output_path, args.overwrite)
            try:
                data = json.loads(args.descriptor.read_text(encoding="utf-8"))
            except FileNotFoundError as error:
                raise ColorMatcherError(
                    f"descriptor not found: {args.descriptor}"
                ) from error
            except json.JSONDecodeError as error:
                raise ColorMatcherError(f"invalid descriptor JSON: {error}") from error
            space, luts = _prepare_descriptor(data)
            _apply_image(args.image, output_path, space, luts, args.quality)
            print(f"wrote {output_path}")
            return 0
        raise ColorMatcherError(f"unknown command: {args.command}")
    except ColorMatcherError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
