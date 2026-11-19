"""AnyPaint-style crop preparation and selection-bounded compositing."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from . import config
from .pipeline import expand_bounds


@dataclass(frozen=True)
class Flux3Crop:
    bounds: tuple[int, int, int, int]
    source: np.ndarray
    mask: np.ndarray
    reference: np.ndarray


def prepare(image: np.ndarray, mask: np.ndarray) -> Flux3Crop | None:
    if image.shape[:2] != mask.shape[:2]:
        raise ValueError("image and mask dimensions differ")
    selected = mask >= 127
    rows = np.flatnonzero(selected.any(axis=1))
    cols = np.flatnonzero(selected.any(axis=0))
    if not len(rows):
        return None
    bounds = expand_bounds(
        (int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1),
        image.shape[1], image.shape[0], config.FLUX3_CONTEXT,
    )
    left, top, right, bottom = bounds
    source = image[top:bottom, left:right]
    local_mask = selected[top:bottom, left:right].astype(np.uint8)
    height, width = source.shape[:2]
    scale = config.FLUX3_RESOLUTION / math.sqrt(width * height)
    size = (max(16, round(width * scale / 16) * 16),
            max(16, round(height * scale / 16) * 16))
    reference = cv2.resize(source, size, interpolation=cv2.INTER_LANCZOS4)
    resized_mask = cv2.resize(local_mask, size, interpolation=cv2.INTER_NEAREST) > 0
    reference[resized_mask] = 128
    return Flux3Crop(bounds, source, local_mask, reference)


def composite(image: np.ndarray, crop: Flux3Crop, generated: np.ndarray) -> np.ndarray:
    height, width = crop.source.shape[:2]
    generated = cv2.resize(generated, (width, height), interpolation=cv2.INTER_LANCZOS4)
    radius = max(1, round(48 * width / crop.reference.shape[1]))
    ring = cv2.dilate(crop.mask, np.ones((radius * 2 + 1, radius * 2 + 1), np.uint8)) > 0
    ring &= crop.mask == 0
    corrected = generated.astype(np.float32)
    if ring.any():
        offset = np.median(crop.source[ring].astype(np.float32) - corrected[ring], axis=0)
        corrected = np.clip(corrected + offset, 0, 255)
    result = image.copy()
    left, top, right, bottom = crop.bounds
    target = result[top:bottom, left:right]
    selected = crop.mask > 0
    # Do not feather source lettering back in, or paint beyond the accepted mask.
    target[selected] = np.rint(corrected[selected]).astype(np.uint8)
    return result
