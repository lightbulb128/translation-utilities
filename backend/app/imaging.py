"""Pixel work: decode a scan, apply the rotate/crop/stretch transform, encode."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from .geometry import clamp_crop, rotation_matrix


def probe(path: Path) -> tuple[int, int, str, Optional[float]]:
    """Width, height, PIL mode and DPI without decoding pixel data."""
    with Image.open(path) as im:
        dpi = im.info.get("dpi")
        if isinstance(dpi, (tuple, list)):
            dpi = float(dpi[0]) if dpi else None
        return im.width, im.height, im.mode, (float(dpi) if dpi else None)


def load(path: Path, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, flags)
    if image is None:
        raise ValueError(f"cannot decode {path.name}")
    return image


def _white_like(image: np.ndarray) -> list[int] | int:
    value = 255
    if image.ndim == 3:
        return [value] * image.shape[2]
    return value


def transform(
    image: np.ndarray,
    angle: float,
    crop: dict[str, int],
    scale_x: float = 1.0,
    scale_y: float = 1.0,
) -> np.ndarray:
    h, w = image.shape[:2]
    if abs(angle) > 1e-6:
        matrix, nw, nh = rotation_matrix(angle, w, h)
        rotated = cv2.warpAffine(
            image,
            matrix,
            (nw, nh),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=_white_like(image),
        )
    else:
        rotated, nw, nh = image, w, h

    rect = clamp_crop(crop["x"], crop["y"], crop["w"], crop["h"], nw, nh)
    out = rotated[rect["y"] : rect["y"] + rect["h"], rect["x"] : rect["x"] + rect["w"]]

    target_w = max(1, int(round(rect["w"] * scale_x)))
    target_h = max(1, int(round(rect["h"] * scale_y)))
    if (target_w, target_h) != (rect["w"], rect["h"]):
        shrinking = target_w * target_h < rect["w"] * rect["h"]
        out = cv2.resize(
            out,
            (target_w, target_h),
            interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_CUBIC,
        )
    return np.ascontiguousarray(out)


def save_png(path: Path, image: np.ndarray, dpi: Optional[float] = None, quality: int = 3) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if image.ndim == 2:
        pil = Image.fromarray(image)
    elif image.shape[2] == 4:
        pil = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGRA2RGBA))
    else:
        pil = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    kwargs: dict[str, object] = {"compress_level": max(0, min(9, quality))}
    if dpi:
        kwargs["dpi"] = (dpi, dpi)
    pil.save(path, format="PNG", **kwargs)
