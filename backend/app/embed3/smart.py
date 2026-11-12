"""Source-guided lettering proposals. All measurements use the actual chosen face."""

from __future__ import annotations

import math
import threading
import unicodedata
from dataclasses import dataclass
from typing import Callable

import cv2
import jieba
import numpy as np

from ..models import Embed3TextLayer, TranslateBubble
from . import text as text_engine
from .fonts import FontFace

_tokenizer = jieba.Tokenizer()
_tokenizer_lock = threading.Lock()
OPENING = set("（([{《「『【〈“‘")
CLOSING = set("，。！？；：、）)]}》」』】〉”’…")
# Leading comes from the text style panel, never from the source pixels: a measured
# pitch drifts with font metrics, superscripts and uneven source spacing.
DEFAULT_LINE_HEIGHT = 1.2
# Projection bands measure glyph *ink*, not the em square. Across the installed CJK
# faces the median column/row band is 0.88 em (10th percentile 0.81), so dividing
# by this ratio turns the measured band back into a font size.
INK_TO_EM = 0.88
# Imported sizes follow the editor's 6 px font-size steps, so analyzed and
# box-fitted text always lands on the same grid the +/- hotkeys use.
SIZE_STEP = 6


def snap_font_size(size: float) -> float:
    """Largest multiple of 6 that does not exceed ``size``.

    Fitted sizes are upper bounds (they are the largest value whose ink fits), so
    rounding down keeps the result inside the balloon; sizes below one step stay
    as they are.
    """
    size = max(text_engine.MIN_FONT_SIZE, float(size))
    if size < SIZE_STEP:
        return size
    return float(int(size // SIZE_STEP) * SIZE_STEP)


@dataclass
class Analysis:
    x: int
    y: int
    safe: np.ndarray
    removal: np.ndarray | None
    background: str
    foreground: str
    vertical: bool
    rotation: float
    size: float
    line_height: float
    lines: int
    warnings: list[str]


def color_hex(values: np.ndarray) -> str:
    return "#" + "".join(f"{int(round(float(value))):02x}" for value in values)


def _dominant(values: np.ndarray) -> np.ndarray:
    """Modal colour of a sample: the median of pixels in its peak luminance bin.

    A balloon's paper fills most of its interior even when the text mask misses
    glyphs, so the peak bin is the background colour.
    """
    if len(values) < 16:
        return np.median(values, axis=0)
    luminance = values.mean(axis=1)
    histogram, edges = np.histogram(luminance, bins=32, range=(0.0, 256.0))
    peak = int(np.argmax(histogram))
    near = (luminance >= edges[peak]) & (luminance <= edges[peak + 1])
    if int(np.count_nonzero(near)) < 16:
        return np.median(values, axis=0)
    return np.median(values[near], axis=0)


def _runs(profile: np.ndarray) -> list[tuple[int, int]]:
    smooth = np.convolve(profile, np.ones(3) / 3, mode="same")
    active = smooth > max(0.015, float(smooth.max()) * 0.18)
    edges = np.diff(np.pad(active.astype(np.int8), 1))
    return [
        (int(start), int(end))
        for start, end in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
        if end - start >= 2
    ]


def typography(ink: np.ndarray, direction: str) -> tuple[bool, float, float, bool, int]:
    occupied_y, occupied_x = np.nonzero(ink)
    if not len(occupied_y):
        vertical = direction != "horizontal" if direction != "unknown" else ink.shape[0] >= ink.shape[1]
        return vertical, 0.0, max(4.0, min(ink.shape) / 3), False, 1
    ink = ink[int(occupied_y.min()):int(occupied_y.max()) + 1, int(occupied_x.min()):int(occupied_x.max()) + 1]
    height, width = ink.shape
    scale = min(1.0, 512 / max(height, width))
    work = cv2.resize(ink.astype(np.uint8), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    columns = _runs(work.mean(axis=0))
    rows = _runs(work.mean(axis=1))
    vertical_score = work.shape[0] / max(1.0, np.median([b - a for a, b in columns]) if columns else width)
    horizontal_score = work.shape[1] / max(1.0, np.median([b - a for a, b in rows]) if rows else height)
    certain = bool(columns and rows and max(vertical_score, horizontal_score) > 1.5 * min(vertical_score, horizontal_score))
    if certain:
        vertical = bool(vertical_score > horizontal_score)
    elif direction != "unknown":
        vertical = direction == "vertical"
    else:
        vertical = height >= width * 0.8
    axis = 0 if vertical else 1
    best_angle, best_score = 0, float(np.var(work.mean(axis=axis)))
    baseline = best_score
    for angle in (-6, -3, 3, 6):
        matrix = cv2.getRotationMatrix2D((work.shape[1] / 2, work.shape[0] / 2), angle, 1)
        rotated = cv2.warpAffine(work, matrix, (work.shape[1], work.shape[0]))
        score = float(np.var(rotated.mean(axis=axis)))
        if score > best_score:
            best_angle, best_score = angle, score
    if best_score < baseline * 1.15:
        best_angle = 0
    if best_angle:
        matrix = cv2.getRotationMatrix2D((work.shape[1] / 2, work.shape[0] / 2), best_angle, 1)
        work = cv2.warpAffine(work, matrix, (work.shape[1], work.shape[0]))
    bands = _runs(work.mean(axis=axis))
    widths = [end - start for start, end in bands]
    size = float(np.median(widths)) / (scale * INK_TO_EM) if widths else min(width, height) / 3
    return vertical, float(-best_angle), max(4.0, size), certain, max(1, len(bands))


def analyse(
    pixels: np.ndarray,
    bubble: TranslateBubble,
    x: int,
    y: int,
    text_mask: np.ndarray | None,
    balloon_mask: np.ndarray | None,
    *,
    shared_balloon: bool = False,
    line_height: float = DEFAULT_LINE_HEIGHT,
) -> Analysis:
    height, width = pixels.shape[:2]
    box = bubble.box
    left, top = max(0, box.x - x), max(0, box.y - y)
    right, bottom = min(width, box.x + box.w - x), min(height, box.y + box.h - y)
    if right <= left or bottom <= top:
        raise ValueError(f"translation region {bubble.id} is outside the source page")
    area = np.zeros((height, width), dtype=np.uint8)
    area[top:bottom, left:right] = 1
    warnings: list[str] = []
    candidate = area.astype(bool) if text_mask is None else text_mask & area.astype(bool)
    if not candidate.any():
        candidate = area.astype(bool)
        warnings.append("Text mask is empty at the annotation; using its box for layout.")
    radius = max(2, round(min(box.w, box.h) * 0.08))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius * 2 + 1, radius * 2 + 1))
    # Text masks routinely under-cover, which drags glyph pixels into the ring.
    # The balloon interior is the reliable paper sample whenever we have one.
    interior = None
    if balloon_mask is not None:
        interior = cv2.erode(balloon_mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        if int(np.count_nonzero(interior)) < 16:
            interior = None
    if interior is not None:
        values = pixels[interior]
    else:
        ring = cv2.dilate(candidate.astype(np.uint8), kernel) > 0
        ring &= ~candidate
        if balloon_mask is not None:
            ring &= balloon_mask
        values = pixels[ring]
    interior_sample = interior is not None
    if len(values) < 16:
        values = np.concatenate((pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]))
        warnings.append("Background sampling is uncertain; check text colour.")
    background = _dominant(values) if interior_sample else np.median(values, axis=0)
    distance = np.max(np.abs(pixels.astype(np.float32) - background), axis=2)
    ink = (distance > 35) & area.astype(bool)
    foreground_values = pixels[ink]
    if len(foreground_values) >= 4:
        differences = np.max(np.abs(foreground_values.astype(np.float32) - background), axis=1)
        core = foreground_values[differences >= np.percentile(differences, 70)]
        foreground = np.median(core, axis=0)
        if np.percentile(np.max(np.abs(core.astype(np.float32) - foreground), axis=1), 80) > 35:
            warnings.append("Original lettering has mixed colours; check the proposed text colour.")
    else:
        foreground = np.full(3, 0 if float(background.mean()) > 128 else 255)
        warnings.append("Original lettering was not isolated; using a contrasting text colour.")
    vertical, rotation, size, certain, lines = typography(ink[top:bottom, left:right], bubble.direction)
    if not certain and bubble.direction == "unknown":
        warnings.append("Orientation is ambiguous; check the proposed direction.")
    if balloon_mask is None:
        safe = area.astype(bool)
        fill = None
        interior_ok = False
        warnings.append("No associated balloon mask; fitting within the annotation box.")
    else:
        field = cv2.distanceTransform(balloon_mask.astype(np.uint8), cv2.DIST_L2, 5)
        # Text may sit closer to the outline than the cleanup fill: the fill keeps a
        # quarter-em ring so it never grazes the balloon stroke, while the text inset
        # only clears the stroke itself.
        safe = field > max(2, round(size * 0.1))
        fill = field > max(3, round(size * 0.25))
        interior_ok = bool(safe.any())
        if not interior_ok:
            safe = area.astype(bool)
            warnings.append("Balloon interior is too small; fitting within the annotation box.")
    if shared_balloon:
        safe &= area.astype(bool)
    removal = None
    reasons: list[str] = []
    if balloon_mask is None:
        reasons.append("no associated balloon mask")
    elif not interior_ok:
        reasons.append("balloon interior is too small to fill")
    if len(foreground_values) < 4:
        reasons.append("original lettering could not be isolated")
    if len(values) < 16:
        reasons.append("not enough background samples")
    # The fill repaints the whole balloon interior, so it may only hold paper and
    # lettering; tone, shading or artwork would be erased as well.
    if interior_sample:
        deviation_bg = np.max(np.abs(values.astype(np.float32) - background), axis=1)
        deviation_fg = np.max(np.abs(values.astype(np.float32) - foreground), axis=1)
        flat = float(((deviation_bg <= 12) | (deviation_fg <= 24)).mean())
        if flat < 0.95:
            reasons.append(f"balloon interior is not flat ({flat:.0%} paper or lettering)")
    if bubble.kind == "inside_bubble" and not reasons and fill is not None:
        removal = fill.copy()
        # A shared balloon must not erase the other entries' lettering.
        if shared_balloon:
            removal &= area.astype(bool)
        if not removal.any():
            removal = None
            reasons.append("balloon interior is too small to fill")
    if removal is None:
        warnings.append("No automatic cleanup: " + "; ".join(reasons or ["not an inside-balloon region"]) + ".")
    return Analysis(
        x, y, safe, removal, color_hex(background), color_hex(foreground),
        vertical, rotation, size, line_height, lines, warnings,
    )


def basic_text(
    face: FontFace, bubble: TranslateBubble, line_height: float = DEFAULT_LINE_HEIGHT,
) -> Embed3TextLayer:
    value = bubble.translation.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if len(value) > 2000:
        raise ValueError(f"region {bubble.id} has more than 2000 characters; split it before importing")
    vertical = bubble.box.h >= bubble.box.w
    plan, shaped = text_engine.plan(face, value, size=100, vertical=vertical, line_height=line_height)
    if any(not glyph.gid and glyph.char.strip() for column in shaped for glyph in column):
        raise ValueError(f"selected font cannot render some characters in region {bubble.id}; choose another font")
    size = max(text_engine.MIN_FONT_SIZE, min(
        text_engine.MAX_FONT_SIZE, 100 * bubble.box.w / max(1, plan.width),
        100 * bubble.box.h / max(1, plan.height),
    ))
    for _ in range(12):
        size = round(size, 3)
        block = text_engine.render(face, value, size=size, vertical=vertical, line_height=line_height)
        if block.width <= bubble.box.w and block.height <= bubble.box.h or size <= text_engine.MIN_FONT_SIZE:
            break
        size = max(text_engine.MIN_FONT_SIZE, size * 0.9)
    size = snap_font_size(size)
    block = text_engine.render(face, value, size=size, vertical=vertical, line_height=line_height)
    return Embed3TextLayer(
        id="", bubbleId=bubble.id, fontId=face.info.id, text=value, fontSize=size,
        vertical=vertical, anchorX=bubble.box.x + bubble.box.w / 2,
        y=bubble.box.y + (bubble.box.h - block.height) / 2, lineHeight=line_height,
    )


def graphemes(value: str) -> list[str]:
    groups: list[str] = []
    for char in value:
        if groups and (unicodedata.combining(char) or char in "\ufe0e\ufe0f\u200d" or groups[-1].endswith("\u200d")):
            groups[-1] += char
        else:
            groups.append(char)
    return groups


def break_costs(value: str, units: list[str]) -> list[float]:
    with _tokenizer_lock:
        boundaries = {end for _word, _start, end in _tokenizer.tokenize(value)}
    costs = [0.0]
    offset = 0
    for index, unit in enumerate(units[:-1]):
        offset += len(unit)
        before, after = unit[-1], units[index + 1][0]
        cost = 0.0 if offset in boundaries else 8.0
        if before in OPENING or after in CLOSING:
            cost += 50.0
        if before.isascii() and after.isascii() and before.isalnum() and after.isalnum():
            cost += 20.0
        costs.append(cost)
    costs.append(0.0)
    return costs


def balanced_lines(units: list[str], advances: list[float], costs: list[float], count: int) -> tuple[str, float]:
    prefix = np.concatenate(([0.0], np.cumsum(advances)))
    target = float(prefix[-1]) / count
    n = len(units)
    largest = max(advances)
    previous: dict[int, tuple[float, list[int]]] = {0: (0.0, [])}
    for line in range(count):
        current: dict[int, tuple[float, list[int]]] = {}
        for start, (score, breaks) in previous.items():
            remaining = count - line - 1
            limit = n - remaining
            low = max(start + 1, int(np.searchsorted(prefix, target * (line + 0.25))))
            high = min(limit, int(np.searchsorted(prefix, target * (line + 1.75))))
            ends = [n] if remaining == 0 else range(low, high + 1)
            for end in ends:
                length = float(prefix[end] - prefix[start])
                if length > target * 2 + largest and end > start + 1:
                    break
                penalty = ((length - target) / max(target, 1)) ** 2 + costs[end]
                if count > 1 and end - start == 1:
                    penalty += 2
                total = score + penalty
                if end not in current or total < current[end][0]:
                    current[end] = total, [*breaks, end]
        previous = current
    if n not in previous:
        raise ValueError("could not construct a line-break proposal")
    score, ends = previous[n]
    starts = [0, *ends[:-1]]
    return "\n".join("".join(units[start:end]) for start, end in zip(starts, ends)), score


def fit_text(face: FontFace, bubble: TranslateBubble, analysis: Analysis) -> Embed3TextLayer:
    value = bubble.translation.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if len(value) > 2000:
        raise ValueError(f"region {bubble.id} has more than 2000 characters; split it before importing")
    _, shaped = text_engine.plan(face, value.replace("\n", ""), size=100, vertical=analysis.vertical)
    if any(not glyph.gid and glyph.char.strip() for column in shaped for glyph in column):
        raise ValueError(f"selected font cannot render some characters in region {bubble.id}; choose another font")
    rows, cols = np.nonzero(analysis.safe)
    left, right, top, bottom = int(cols.min()), int(cols.max()) + 1, int(rows.min()), int(rows.max()) + 1
    available_w, available_h = right - left, bottom - top
    source_size = max(4.0, analysis.size)
    candidates: list[tuple[float, str, float]] = []
    if "\n" in value:
        layouts = [(value, 0.0)]
    else:
        units = graphemes(value)
        advances = [
            text_engine.plan(face, unit, size=100, vertical=analysis.vertical)[0].extent
            for unit in units
        ]
        costs = break_costs(value, units)
        ratio = available_w / max(1, available_h) if analysis.vertical else available_h / max(1, available_w)
        maximum = min(len(units), 24, max(4, math.ceil(math.sqrt(len(units) * ratio) * 2 + 2)))
        layouts = [balanced_lines(units, advances, costs, count) for count in range(1, maximum + 1)]
    for wrapped, penalty in layouts:
        plan, _columns = text_engine.plan(
            face, wrapped, size=100, vertical=analysis.vertical, line_height=analysis.line_height,
        )
        size = min(source_size, 100 * available_w / max(1, plan.width), 100 * available_h / max(1, plan.height))
        size = max(text_engine.MIN_FONT_SIZE, size)
        score = (
            abs(math.log(size / source_size)) * 3 + penalty
            + max(0, 0.7 - size / source_size) * 20
            + abs(math.log(plan.columns / analysis.lines)) * 0.5
        )
        candidates.append((score, wrapped, size))
    candidates.sort(key=lambda item: item[0])
    center_x = bubble.box.x + bubble.box.w / 2 - analysis.x
    center_y = bubble.box.y + bubble.box.h / 2 - analysis.y
    best: Embed3TextLayer | None = None
    fitted: Embed3TextLayer | None = None
    fitted_score = math.inf

    def place(size: float, wrapped: str) -> Embed3TextLayer | None:
        """Render at `size` and return the first placement whose ink stays inside safe."""
        nonlocal best
        size = round(size, 3)
        block = text_engine.render(
            face, wrapped, size=size, vertical=analysis.vertical,
            line_height=analysis.line_height, color=analysis.foreground, rotation=analysis.rotation,
        )
        ink = np.asarray(block.image.getchannel("A")) > 0
        for dx, dy in ((0, 0), (0, -0.1), (0, 0.1), (-0.1, 0), (0.1, 0)):
            px = round(center_x + dx * available_w - block.width / 2)
            py = round(center_y + dy * available_h - block.height / 2)
            layer = Embed3TextLayer(
                id="", bubbleId=bubble.id, anchorX=analysis.x + px + block.anchor_x,
                y=analysis.y + py + block.anchor_y, text=wrapped, fontId=face.info.id,
                fontSize=size, color=analysis.foreground, vertical=analysis.vertical,
                rotation=analysis.rotation, lineHeight=analysis.line_height,
            )
            if best is None or size < best.fontSize:
                best = layer
            if px < 0 or py < 0 or px + block.width > analysis.safe.shape[1] or py + block.height > analysis.safe.shape[0]:
                continue
            under = analysis.safe[py:py + block.height, px:px + block.width]
            if np.all(under[ink]):
                return layer
        return None

    for _score, wrapped, initial_size in candidates[:4]:
        if _score >= fitted_score:
            continue
        low: tuple[float, Embed3TextLayer] | None = None
        high = initial_size
        layer = place(initial_size, wrapped)
        if layer is not None:
            low = (initial_size, layer)
        else:
            size = initial_size
            for _attempt in range(18):
                if size <= text_engine.MIN_FONT_SIZE:
                    break
                size = max(text_engine.MIN_FONT_SIZE, size * 0.85)
                layer = place(size, wrapped)
                if layer is not None:
                    low = (size, layer)
                    break
                high = size
        if low is None:
            continue
        # 0.85 is a coarse step; approach the largest size that still fits.
        for _attempt in range(6):
            if high <= low[0] * 1.02:
                break
            middle = round(math.sqrt(low[0] * high), 3)
            if middle <= low[0]:
                break
            layer = place(middle, wrapped)
            if layer is None:
                high = middle
            else:
                low = (middle, layer)
        size, layer = low
        score = _score + math.log(initial_size / size) * 3
        if score < fitted_score:
            fitted, fitted_score = layer, score
    if fitted is not None:
        return _snapped_layer(place, fitted)
    if best is None:
        raise ValueError(f"could not fit region {bubble.id}")
    analysis.warnings.append("Text does not fit the safe area even at minimum size; manual adjustment required.")
    return _snapped_layer(place, best)


def _snapped_layer(
    place: Callable[[float, str], Embed3TextLayer | None], layer: Embed3TextLayer,
) -> Embed3TextLayer:
    """Re-place a fitted layer at the nearest lower 6 px size, keeping its centre."""
    snapped = snap_font_size(layer.fontSize)
    if snapped >= layer.fontSize:
        return layer
    replacement = place(snapped, layer.text)
    if replacement is not None:
        return replacement
    layer.fontSize = snapped
    return layer
