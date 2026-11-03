"""Automatic page alignment proposal for a single scanned page.

The detector looks for the paper sheet (a large, roughly rectangular region that
differs from the scanner background), estimates its rotation from the sheet
edges and returns the crop rectangle in the rotated frame.

Everything here works on a downscaled proxy; the caller scales the result back
to full resolution.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from .geometry import format_angle


@dataclass
class Detection:
    angle: float
    crop: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    confidence: float = 0.0
    edges: list[str] = field(default_factory=list)


def _rot_points(points: np.ndarray, angle: float, cx: float, cy: float) -> np.ndarray:
    a = math.radians(angle)
    c, s = math.cos(a), math.sin(a)
    x = points[:, 0] - cx
    y = points[:, 1] - cy
    return np.stack([c * x + s * y, -s * x + c * y], axis=1)


def _robust_slope(u: np.ndarray, v: np.ndarray) -> tuple[float, float, int]:
    """Least-squares slope of v = m*u + b with iterative outlier rejection."""
    u = u.astype(np.float64)
    v = v.astype(np.float64)
    mask = np.ones(u.size, dtype=bool)
    slope, intercept = 0.0, (float(np.median(v)) if v.size else 0.0)
    for _ in range(5):
        if mask.sum() < 16:
            break
        a = np.stack([u[mask], np.ones(int(mask.sum()))], axis=1)
        coef, *_ = np.linalg.lstsq(a, v[mask], rcond=None)
        slope, intercept = float(coef[0]), float(coef[1])
        resid = np.abs(v - (slope * u + intercept))
        scale = float(np.median(resid[mask]))
        keep = resid < max(1.5, 3.0 * max(scale, 0.25))
        if keep.sum() == mask.sum() or keep.sum() < 16:
            break
        mask = keep
    return slope, intercept, int(mask.sum())


def _border_background(gray: np.ndarray) -> float:
    band = max(2, min(6, min(gray.shape) // 200))
    border = np.concatenate(
        [
            gray[:band].ravel(),
            gray[-band:].ravel(),
            gray[:, :band].ravel(),
            gray[:, -band:].ravel(),
        ]
    )
    return float(np.median(border))


def _tone_mask(gray: np.ndarray) -> np.ndarray:
    background = _border_background(gray)
    h, w = gray.shape
    centre = float(np.median(gray[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3]))
    _, seeds = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if centre < background:
        seeds = cv2.bitwise_not(seeds)
    return cv2.morphologyEx(seeds, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def _flood_mask(gray: np.ndarray, tolerance: int = 12) -> np.ndarray:
    """Everything not reachable from the scan corners at ~constant tone."""
    h, w = gray.shape
    flood = np.zeros((h + 2, w + 2), np.uint8)
    scratch = gray.copy()
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8)
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if flood[seed[1] + 1, seed[0] + 1] == 0:
            cv2.floodFill(scratch, flood, seed, 255, tolerance, tolerance, flags)
    page = (flood[1:-1, 1:-1] == 0).astype(np.uint8)
    return cv2.morphologyEx(page, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def _largest_sheet(mask: np.ndarray, min_area_ratio: float) -> tuple[np.ndarray, int]:
    h, w = mask.shape
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    best_index, best_score = 0, 0.0
    for index in range(1, count):
        x, y, cw, ch, area = stats[index]
        if area < min_area_ratio * mask.size:
            continue
        clipped = x <= 1 or y <= 1 or x + cw >= w - 1 or y + ch >= h - 1
        score = area * (0.45 if clipped else 1.0)
        if score > best_score:
            best_score, best_index = score, index
    if best_index == 0:
        return np.zeros_like(mask), 0

    sheet = (labels == best_index).astype(np.uint8)
    contours, _ = cv2.findContours(sheet, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(sheet, contours, -1, 1, thickness=cv2.FILLED)
    return sheet, best_index


def _rectangularity(sheet: np.ndarray) -> float:
    ys, xs = np.nonzero(sheet)
    if xs.size == 0:
        return 0.0
    points = np.stack([xs, ys], axis=1).astype(np.float32)
    (_, _), (rw, rh), _ = cv2.minAreaRect(points)
    area = rw * rh
    return float(xs.size) / area if area > 0 else 0.0


def _page_mask(gray: np.ndarray, min_area_ratio: float) -> tuple[np.ndarray, list[str]]:
    """Pick the most page-like region among a few segmentation strategies."""
    h, w = gray.shape
    candidates: list[tuple[str, np.ndarray]] = [
        ("tone", _tone_mask(gray)),
        ("flood", _flood_mask(gray)),
    ]

    best: tuple[float, str, np.ndarray, int] | None = None
    for tag, raw in candidates:
        sheet, index = _largest_sheet(raw, min_area_ratio)
        if index == 0:
            continue
        quality = _rectangularity(sheet)
        if 0.2 <= sheet.sum() / sheet.size <= 0.98:
            quality += 0.15
        if best is None or quality > best[0]:
            best = (quality, tag, sheet, index)
    if best is None:
        return np.zeros_like(gray, dtype=np.uint8), ["page boundary not found"]

    _, tag, sheet, _ = best
    warnings: list[str] = []
    if _rectangularity(sheet) < 0.85:
        warnings.append("page outline is irregular; check the result")

    ys, xs = np.nonzero(sheet)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    if x0 <= 1:
        warnings.append("page touches left edge of scan")
    if y0 <= 1:
        warnings.append("page touches top edge of scan")
    if x1 >= w - 2:
        warnings.append("page touches right edge of scan")
    if y1 >= h - 2:
        warnings.append("page touches bottom edge of scan")
    return sheet, warnings


def _edge_angles(mask: np.ndarray) -> list[tuple[str, float, int]]:
    """Correction angle implied by each sheet edge, as (name, degrees, length).

    A positive value means "rotate the content counter-clockwise by this much".
    For a horizontal edge with measured slope m, rotating the content by theta
    produces slope -tan(theta), so the correction is +atan(m). For a vertical
    edge with slope m along y, the correction is -atan(m).
    """
    h, w = mask.shape
    out: list[tuple[str, float, int]] = []
    cols = np.flatnonzero(mask.any(axis=0))
    rows = np.flatnonzero(mask.any(axis=1))
    if cols.size < 20 or rows.size < 20:
        return out

    def trimmed(span: np.ndarray, extent: int) -> np.ndarray:
        lo = span[0] + (span[-1] - span[0]) * 0.05
        hi = span[0] + (span[-1] - span[0]) * 0.95
        return np.flatnonzero((np.arange(extent) >= lo) & (np.arange(extent) <= hi))

    col_sel = trimmed(cols, w)
    row_sel = trimmed(rows, h)
    if col_sel.size < 20 or row_sel.size < 20:
        return out

    top = mask.argmax(axis=0).astype(np.float64)
    bottom = (h - 1 - mask[::-1].argmax(axis=0)).astype(np.float64)
    left = mask.argmax(axis=1).astype(np.float64)
    right = (w - 1 - mask[:, ::-1].argmax(axis=1)).astype(np.float64)

    for name, idx, vals in (("top", col_sel, top), ("bottom", col_sel, bottom)):
        if idx[0] <= 1 or idx[-1] >= w - 2:
            continue
        slope, _, samples = _robust_slope(idx, vals[idx])
        angle = math.degrees(math.atan(slope))
        if abs(angle) < 5.0 and samples >= 16:
            out.append((name, angle, int(idx[-1] - idx[0])))

    for name, idx, vals in (("left", row_sel, left), ("right", row_sel, right)):
        if idx[0] <= 1 or idx[-1] >= h - 2:
            continue
        slope, _, samples = _robust_slope(idx, vals[idx])
        angle = -math.degrees(math.atan(slope))
        if abs(angle) < 5.0 and samples >= 16:
            out.append((name, angle, int(idx[-1] - idx[0])))
    return out


def _weighted_median(values: list[tuple[float, float]]) -> float:
    ordered = sorted(values, key=lambda item: item[0])
    total = sum(weight for _, weight in ordered)
    running = 0.0
    for value, weight in ordered:
        running += weight
        if running >= total / 2.0:
            return value
    return ordered[-1][0]


def detect_page(gray: np.ndarray, margin: float = 0.0, min_area_ratio: float = 0.05) -> Detection:
    h, w = gray.shape[:2]
    mask, warnings = _page_mask(gray, min_area_ratio)
    if not mask.any():
        return Detection(angle=0.0, crop={"x": 0, "y": 0, "w": w, "h": h}, warnings=warnings)

    edges = _edge_angles(mask)
    if edges:
        angle = _weighted_median([(value, float(length)) for _, value, length in edges])
        confidence = min(1.0, 0.35 + 0.2 * len(edges))
    else:
        angle = 0.0
        confidence = 0.2
        warnings.append("could not measure page edges (rotation set to 0)")
    angle = format_angle(angle)

    ys, xs = np.nonzero(mask)
    points = np.stack([xs, ys], axis=1).astype(np.float64)
    if points.shape[0] > 200_000:
        points = points[:: max(1, points.shape[0] // 200_000)]

    cx, cy = w / 2.0, h / 2.0
    rotated = _rot_points(points, angle, cx, cy)
    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=np.float64)
    frame = _rot_points(corners, angle, cx, cy)
    rotated += -frame.min(axis=0)

    x0, y0 = rotated.min(axis=0)
    x1, y1 = rotated.max(axis=0)
    x0 += margin
    y0 += margin
    x1 -= margin
    y1 -= margin
    crop = {
        "x": int(round(x0)),
        "y": int(round(y0)),
        "w": max(1, int(round(x1 - x0))),
        "h": max(1, int(round(y1 - y0))),
    }

    if crop["w"] > crop["h"]:
        warnings.append("page is wider than tall (double-page spread?)")
    bbox_area = crop["w"] * crop["h"]
    if bbox_area > 0 and float(mask.sum()) / bbox_area < 0.85:
        confidence *= 0.6

    return Detection(
        angle=angle,
        crop=crop,
        warnings=warnings,
        confidence=round(confidence, 2),
        edges=[name for name, _, _ in edges],
    )
