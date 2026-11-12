"""Selection and fill operations for Embed v3.

A selection is a list of declarative steps (bubble clicks and rectangles) that
are unioned or subtracted. Nothing is painted until the operator presses Fill;
the fill records the selection it used, so replaying the page is deterministic.
"""

from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence

import cv2
import numpy as np
from PIL import Image

from ..models import Embed3SelectionOp
from .text import parse_color

SELECTION_TINT = (56, 132, 255, 112)
# The eraser shows painted raster pixels instead of the current selection.
RASTER_TINT = (255, 122, 46, 120)
MaskLoader = Callable[[str], np.ndarray]


def source_rgb(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB"), dtype=np.uint8)


def _clip_rect(op: Embed3SelectionOp, width: int, height: int) -> tuple[int, int, int, int]:
    x0 = min(max(0, int(op.x)), max(0, width - 1))
    y0 = min(max(0, int(op.y)), max(0, height - 1))
    x1 = min(max(x0 + 1, int(op.x) + int(op.w)), width)
    y1 = min(max(y0 + 1, int(op.y) + int(op.h)), height)
    return x0, y0, x1, y1


def _fill_holes(selected: np.ndarray) -> np.ndarray:
    """Add pixels fully enclosed by the selected region (holes in the paper).

    Only meaningful on a crop whose border ring is unselected: anything touching
    that ring is connected to the page exterior.
    """
    inverse = (~selected).astype(np.uint8)
    padded = np.pad(inverse, 1, constant_values=1)
    _count, labels = cv2.connectedComponents(padded, connectivity=4)
    exterior = labels[0, 0]
    holes = (labels[1:-1, 1:-1] != exterior) & (inverse == 1)
    return selected | holes


def bubble_mask(image: np.ndarray, op: Embed3SelectionOp) -> np.ndarray:
    height, width = image.shape[:2]
    seed = (min(max(0, int(op.x)), width - 1), min(max(0, int(op.y)), height - 1))
    tolerance = int(min(255, max(0, op.tolerance)))
    scratch = np.zeros((height + 2, width + 2), np.uint8)
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8)
    cv2.floodFill(
        image.copy(),
        scratch,
        seed,
        (0, 0, 0),
        (tolerance, tolerance, tolerance),
        (tolerance, tolerance, tolerance),
        flags,
    )
    selected = scratch[1:-1, 1:-1] > 0
    if not selected.any():
        return selected
    # Hole filling and growth only matter around the selected pixels; doing them on
    # the bounding box keeps a bubble click at a few milliseconds on a 25 MP scan.
    rows = np.flatnonzero(selected.any(axis=1))
    cols = np.flatnonzero(selected.any(axis=0))
    grow = int(min(32, max(0, op.grow)))
    pad = grow + 1
    top = max(0, int(rows[0]) - pad)
    bottom = min(height, int(rows[-1]) + 1 + pad)
    left = max(0, int(cols[0]) - pad)
    right = min(width, int(cols[-1]) + 1 + pad)
    region = _fill_holes(selected[top:bottom, left:right])
    if grow:
        kernel = np.ones((grow * 2 + 1, grow * 2 + 1), np.uint8)
        region = cv2.dilate(region.astype(np.uint8), kernel, iterations=1) > 0
    out = np.zeros((height, width), bool)
    out[top:bottom, left:right] = region
    return out


def rect_mask(shape: tuple[int, int], op: Embed3SelectionOp) -> np.ndarray:
    height, width = shape
    x0, y0, x1, y1 = _clip_rect(op, width, height)
    mask = np.zeros((height, width), bool)
    mask[y0:y1, x0:x1] = True
    return mask


def op_mask(
    image: np.ndarray, op: Embed3SelectionOp, mask_loader: MaskLoader | None = None
) -> np.ndarray:
    if op.kind == "mask":
        if mask_loader is None or op.mask is None:
            raise ValueError("saved mask selections require an asset loader")
        patch = mask_loader(op.mask)
        if patch.shape != (op.h, op.w):
            raise ValueError("saved mask dimensions do not match the selection")
        if op.x >= image.shape[1] or op.y >= image.shape[0]:
            raise ValueError("saved mask selection is outside the page")
        out = np.zeros(image.shape[:2], dtype=bool)
        x1 = min(image.shape[1], op.x + op.w)
        y1 = min(image.shape[0], op.y + op.h)
        if x1 > op.x and y1 > op.y:
            out[op.y:y1, op.x:x1] = patch[:y1 - op.y, :x1 - op.x]
        return out
    if op.kind == "rect":
        return rect_mask(image.shape[:2], op)
    return bubble_mask(image, op)


def selection_mask(
    image: np.ndarray, selection: Sequence[Embed3SelectionOp],
    mask_loader: MaskLoader | None = None,
) -> np.ndarray:
    height, width = image.shape[:2]
    mask = np.zeros((height, width), bool)
    for op in selection:
        step = op_mask(image, op, mask_loader)
        if op.subtract:
            mask &= ~step
        else:
            mask |= step
    return mask


def resolve_color(image: np.ndarray, mask: np.ndarray, color: str) -> tuple[int, int, int]:
    if str(color).strip().lower() == "sample":
        total = int(np.count_nonzero(mask))
        if total == 0:
            return (255, 255, 255)
        # A full-page selection can cover tens of millions of pixels; sample a
        # regular grid so the median stays fast and memory-bounded.
        if total > 1_000_000:
            step = max(1, int(math.sqrt(total / 1_000_000)))
            values = image[::step, ::step][mask[::step, ::step]]
        else:
            values = image[mask]
        if values.size == 0:
            return (255, 255, 255)
        median = np.median(values, axis=0)
        return tuple(int(round(value)) for value in median)  # type: ignore[return-value]
    return parse_color(str(color))


def replay(
    image: Image.Image, fills: Iterable, opacity: float = 1.0,
    mask_loader: MaskLoader | None = None,
    patch_loader: Callable[[str], np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Replay fills in order, resolving 'sample' against the pixels at that step.

    Returns the composited RGB array and the mask of pixels the raster layer
    actually covers. Erase fills restore the source pixels under their selection
    and clear that coverage, so they only affect fills replayed before them.
    """
    source = source_rgb(image)
    steps = list(fills)
    pixels = source.copy()
    painted = np.zeros(source.shape[:2], dtype=bool)
    for fill in steps:
        if not getattr(fill, "visible", True):
            continue
        selection = list(getattr(fill, "selection", []) or [])
        if not selection:
            continue
        if getattr(fill, "erase", False):
            mask = selection_mask(pixels, selection, mask_loader)
            if mask.any():
                pixels[mask] = source[mask]
                painted &= ~mask
            continue
        patch = getattr(fill, "patch", None)
        if patch is not None:
            if patch_loader is None:
                raise ValueError("patch replay requires a patch loader")
            rgba = patch_loader(patch.key)
            if rgba.shape != (patch.h, patch.w, 4):
                raise ValueError("saved patch dimensions do not match its metadata")
            if patch.x + patch.w > pixels.shape[1] or patch.y + patch.h > pixels.shape[0]:
                raise ValueError("saved patch is outside the source page")
            target = pixels[patch.y:patch.y + patch.h, patch.x:patch.x + patch.w]
            selected = rgba[:, :, 3] > 0
            target[selected] = rgba[:, :, :3][selected]
            painted[patch.y:patch.y + patch.h, patch.x:patch.x + patch.w] |= selected
            continue
        mask = selection_mask(pixels, selection, mask_loader)
        if not mask.any():
            continue
        pixels[mask] = resolve_color(pixels, mask, str(getattr(fill, "color", "sample")))
        painted |= mask
    level = max(0.0, min(1.0, float(opacity)))
    if level < 1.0:
        # cv2 keeps this in integer math; numpy float32 needs ~10x the time and memory.
        pixels = cv2.addWeighted(source, 1.0 - level, pixels, level, 0.0)
    return pixels, painted


def fill_array(
    image: Image.Image, fills: Iterable, opacity: float = 1.0,
    mask_loader: MaskLoader | None = None,
    patch_loader: Callable[[str], np.ndarray] | None = None,
) -> np.ndarray:
    """Replay fills in order, resolving 'sample' against the pixels at that step.

    ``opacity`` blends the finished raster layer over the untouched source, which
    is what a layer-opacity control means here. Returns the composited RGB array.
    """
    return replay(
        image, fills, opacity, mask_loader=mask_loader, patch_loader=patch_loader,
    )[0]


def apply_fills(image: Image.Image, fills: Iterable, opacity: float = 1.0) -> Image.Image:
    """Replay fills in order, resolving 'sample' against the pixels at that step."""
    return Image.fromarray(fill_array(image, fills, opacity), "RGB")


def overlay_from_mask(
    mask: np.ndarray, max_side: int, tint: tuple[int, int, int, int] = SELECTION_TINT,
) -> tuple[Image.Image, float, int, int, int]:
    """Tinted preview-sized overlay plus coverage stats for a selection mask."""
    height, width = mask.shape
    pixels = int(np.count_nonzero(mask))
    coverage = round(100.0 * pixels / float(max(1, width * height)), 2)
    scale = min(1.0, float(max_side) / float(max(width, height)))
    out_w = max(1, int(round(width * scale)))
    out_h = max(1, int(round(height * scale)))
    if scale < 1.0:
        # `view` avoids copying the full-resolution mask before the resize.
        flat = np.ascontiguousarray(mask.view(np.uint8))
        resized = cv2.resize(flat, (out_w, out_h), interpolation=cv2.INTER_AREA) > 0
    else:
        resized = mask
    rgba = np.empty((out_h, out_w, 4), np.uint8)
    # Per-plane writes: `rgba[resized] = tint` costs ~90 ms on a full page.
    rgba[..., 0] = tint[0]
    rgba[..., 1] = tint[1]
    rgba[..., 2] = tint[2]
    rgba[..., 3] = resized.view(np.uint8) * tint[3]
    return Image.fromarray(rgba, "RGBA"), coverage, pixels, out_w, out_h


def preview_overlay(
    image: np.ndarray,
    selection: Sequence[Embed3SelectionOp],
    max_side: int,
) -> tuple[Image.Image, float, int, int, int]:
    """Tinted PNG-sized selection overlay plus coverage stats."""
    return overlay_from_mask(selection_mask(image, selection), max_side)
