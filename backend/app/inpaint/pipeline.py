"""Masked-region tiling shared by every inpainting model.

The layout follows koharu's cleanup stage: connected mask components are packed
into at most 512 px inference boxes, large components are split into 512 px
cores, and each crop keeps a 128 px context ring. Only mask pixels inside a
tile's own core are written back, so overlapping context never leaks one
component's reconstruction into another.
"""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass
from typing import Callable, TextIO

import cv2
import numpy as np
from tqdm import tqdm

from .config import DEFAULT_TILE_CONTEXT, DEFAULT_TILE_SIZE

Inference = Callable[[np.ndarray, np.ndarray], np.ndarray]

_active = threading.local()


@dataclass
class Tile:
    labels: list[int]
    core: tuple[int, int, int, int]
    crop: tuple[int, int, int, int]


class _TerminalProgress:
    """Two-level terminal bar: finished tiles plus the model's current stage.

    ``tqdm`` supplies both bars, their rate and ETA. Model stages without
    counts (prompt conditioning, VAE decode) appear as a postfix on the tile
    bar; a counted stage (sampling steps, output encoding) opens a second bar
    so a slow FLUX tile is not a black box between tile updates.
    """

    TILE_FORMAT = (
        "{desc} {percentage:3.0f}% |{bar}| {n_fmt}/{total_fmt} tiles "
        "[{elapsed}<{remaining}] {postfix}"
    )
    STAGE_FORMAT = (
        "{desc}: {percentage:3.0f}% |{bar}| {n_fmt}/{total_fmt} "
        "[{elapsed}<{remaining}, {rate_fmt}]"
    )

    def __init__(self, label: str, total: int, stream: TextIO | None = None) -> None:
        self.label = label
        self.total = total
        self.stream = stream or sys.stderr
        self.enabled = self.stream.isatty()
        self.completed = 0
        self.detail = ""
        self.postfix = ""
        self.key: tuple | None = None
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.bar: tqdm | None = None
        self.stage_bar: tqdm | None = None
        self.previous: _TerminalProgress | None = None

    def __enter__(self) -> _TerminalProgress:
        self.previous = getattr(_active, "bar", None)
        _active.bar = self
        if self.enabled:
            self.bar = tqdm(
                total=self.total,
                desc=self.label,
                unit="tile",
                file=self.stream,
                disable=None,
                dynamic_ncols=True,
                leave=True,
                bar_format=self.TILE_FORMAT,
            )
            self.thread = threading.Thread(target=self._animate, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, exc_type, _exc, _traceback) -> None:
        _active.bar = self.previous
        if self.bar is None:
            return
        self.stopped.set()
        if self.thread is not None:
            self.thread.join()
        with self.lock:
            self._drop_stage()
            if exc_type is None:
                self.bar.set_postfix_str("")
            else:
                self.bar.set_postfix_str(f"{self.detail} failed".strip(), refresh=True)
            self.bar.close()

    def advance(self) -> None:
        self.completed += 1
        if self.bar is None:
            return
        with self.lock:
            self.detail = ""
            self.postfix = ""
            self.key = None
            self._drop_stage()
            self.bar.set_postfix_str("")
            self.bar.update(1)

    def set_progress(
        self,
        stage: str = "",
        detail: str = "",
        completed: int | None = None,
        total: int | None = None,
        unit: str | None = None,
    ) -> None:
        """Show the model's current stage; counted stages get their own bar."""
        text = f"{stage}/{detail}" if detail and detail != stage else str(stage)
        if self.bar is None:
            self.detail = text
            return
        counted = isinstance(completed, int) and isinstance(total, int) and total > 0
        key = (text, completed, total, unit) if counted else text
        with self.lock:
            self.detail = text
            if key == self.key:
                return
            self.key = key
            if not counted:
                self._drop_stage()
                self._set_postfix(text)
                return
            self._set_postfix("")
            unit = _stage_unit(unit)
            if self.stage_bar is not None and (
                total != self.stage_bar.total or completed < self.stage_bar.n
            ):
                self.stage_bar.reset(total=total)
            if self.stage_bar is None:
                self.stage_bar = tqdm(
                    total=total,
                    desc=text,
                    unit=unit,
                    file=self.stream,
                    disable=None,
                    dynamic_ncols=True,
                    leave=False,
                    bar_format=self.STAGE_FORMAT,
                )
            else:
                self.stage_bar.unit = unit
                # Assign directly: set_description() appends its own ": ".
                self.stage_bar.desc = text
            self.stage_bar.n = completed
            self.stage_bar.refresh()

    def _set_postfix(self, text: str) -> None:
        if text == self.postfix:
            return
        self.postfix = text
        self.bar.set_postfix_str(text, refresh=True)

    def _drop_stage(self) -> None:
        if self.stage_bar is not None:
            self.stage_bar.close()
            self.stage_bar = None

    def _animate(self) -> None:
        while not self.stopped.wait(0.5):
            with self.lock:
                if self.stage_bar is not None:
                    self.stage_bar.refresh()
                if self.bar is not None:
                    self.bar.refresh()


def _stage_unit(unit: str | None) -> str:
    """Server units are plural (``steps``/``images``); tqdm wants the singular."""
    return {"steps": "step", "images": "image"}.get((unit or "").lower(), unit or "step")


def report_progress(
    stage: str = "",
    detail: str = "",
    completed: int | None = None,
    total: int | None = None,
    unit: str | None = None,
) -> None:
    """Show the model's current stage on the active terminal bar, if any."""
    bar = getattr(_active, "bar", None)
    if bar is not None:
        bar.set_progress(stage, detail, completed, total, unit)


def expand_bounds(
    bounds: tuple[int, int, int, int], width: int, height: int, context: int
) -> tuple[int, int, int, int]:
    left, top, right, bottom = bounds
    return (
        max(0, left - context),
        max(0, top - context),
        min(width, right + context),
        min(height, bottom + context),
    )


def plan_tiles(
    mask: np.ndarray,
    tile_size: int = DEFAULT_TILE_SIZE,
    context: int = DEFAULT_TILE_CONTEXT,
) -> tuple[np.ndarray, list[Tile]]:
    """Return connected-component labels and non-overlapping inference cores."""
    binary = (mask >= 127).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    height, width = binary.shape
    components = [
        (label, int(stats[label, cv2.CC_STAT_LEFT]), int(stats[label, cv2.CC_STAT_TOP]),
         int(stats[label, cv2.CC_STAT_WIDTH]), int(stats[label, cv2.CC_STAT_HEIGHT]))
        for label in range(1, count)
        if stats[label, cv2.CC_STAT_AREA] > 0
    ]

    bounded: list[Tile] = []
    split: list[Tile] = []
    for label, left, top, comp_width, comp_height in components:
        bounds = (left, top, left + comp_width, top + comp_height)
        if comp_width <= tile_size and comp_height <= tile_size:
            best: tuple[int, int] | None = None
            for index, tile in enumerate(bounded):
                union = _union_bounds(tile.core, bounds)
                if union[2] - union[0] <= tile_size and union[3] - union[1] <= tile_size:
                    growth = _area(union) - _area(tile.core)
                    if best is None or (growth, index) < best:
                        best = (growth, index)
            if best is not None:
                tile = bounded[best[1]]
                tile.labels.append(label)
                tile.core = _union_bounds(tile.core, bounds)
                tile.crop = expand_bounds(tile.core, width, height, context)
            else:
                bounded.append(
                    Tile(
                        labels=[label],
                        core=bounds,
                        crop=expand_bounds(bounds, width, height, context),
                    )
                )
            continue

        for core_top in range(top, top + comp_height, tile_size):
            core_bottom = min(top + comp_height, core_top + tile_size)
            for core_left in range(left, left + comp_width, tile_size):
                core_right = min(left + comp_width, core_left + tile_size)
                core = (core_left, core_top, core_right, core_bottom)
                owned = _component_bounds_in(labels, label, core)
                if owned is not None:
                    split.append(
                        Tile(
                            labels=[label],
                            core=core,
                            crop=expand_bounds(owned, width, height, context),
                        )
                    )

    bounded.extend(split)
    bounded.sort(key=lambda tile: (tile.core[1], tile.core[0], tile.core[3], tile.core[2]))
    return labels, bounded


def inpaint_region(
    image: np.ndarray, mask: np.ndarray, infer: Inference,
    flat_fill: bool = True, progress_label: str = "Inpainting",
) -> np.ndarray:
    """Reconstruct one crop; edit-model reference context must not be tiled away."""
    if image.shape[:2] != mask.shape[:2]:
        raise ValueError("image and mask dimensions differ")
    pending = (mask >= 127).astype(np.uint8)
    output = image.copy()
    if flat_fill:
        output, pending = fill_uniform_components(output, pending)
    if not pending.any():
        return output
    with _TerminalProgress(progress_label, 1) as progress:
        result = infer(output, pending * 255)
        progress.advance()
    return result


def inpaint_tiled(
    image: np.ndarray,
    mask: np.ndarray,
    infer: Inference,
    tile_size: int = DEFAULT_TILE_SIZE,
    context: int = DEFAULT_TILE_CONTEXT,
    flat_fill: bool = True,
    progress_label: str = "Inpainting",
) -> np.ndarray:
    """Run ``infer`` on 512 px cores and composite only the requested pixels."""
    if image.shape[:2] != mask.shape[:2]:
        raise ValueError("image and mask dimensions differ")
    binary = (mask >= 127).astype(np.uint8)
    if not binary.any():
        return image.copy()

    output = image.copy()
    pending = binary
    if flat_fill:
        output, pending = fill_uniform_components(output, binary)
    if not pending.any():
        return output

    labels, tiles = plan_tiles(pending * 255, tile_size, context)
    with _TerminalProgress(progress_label, len(tiles)) as progress:
        for tile in tiles:
            crop_left, crop_top, crop_right, crop_bottom = tile.crop
            crop_image = output[crop_top:crop_bottom, crop_left:crop_right]
            crop_mask = pending[crop_top:crop_bottom, crop_left:crop_right] * 255
            if not crop_mask.any():
                progress.advance()
                continue
            generated = infer(crop_image.copy(), crop_mask)
            if generated.shape[:2] != crop_image.shape[:2]:
                generated = cv2.resize(
                    generated,
                    (crop_image.shape[1], crop_image.shape[0]),
                    interpolation=cv2.INTER_LANCZOS4,
                )
            core_left, core_top, core_right, core_bottom = tile.core
            core_binary = pending[core_top:core_bottom, core_left:core_right]
            core_labels = labels[core_top:core_bottom, core_left:core_right]
            wanted = np.isin(core_labels, tile.labels) & (core_binary > 0)
            if wanted.any():
                source = generated[
                    core_top - crop_top : core_bottom - crop_top,
                    core_left - crop_left : core_right - crop_left,
                ]
                target = output[core_top:core_bottom, core_left:core_right]
                target[wanted] = source[wanted]
            progress.advance()
    return output


def fill_uniform_components(
    image: np.ndarray, mask: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Fill mask components whose surrounding pixels are a flat colour.

    koharu does this for detected bubbles before running a model. Without bubble
    polygons we test the ring around each connected mask component: a white
    balloon interior is uniform, while screentone or artwork fails the check.
    """
    output = image.copy()
    pending = (mask > 0).astype(np.uint8)
    if not pending.any():
        return output, pending
    count, labels, stats, _ = cv2.connectedComponentsWithStats(pending, connectivity=8)
    height, width = pending.shape
    for label in range(1, count):
        left = int(stats[label, cv2.CC_STAT_LEFT])
        top = int(stats[label, cv2.CC_STAT_TOP])
        box_width = int(stats[label, cv2.CC_STAT_WIDTH])
        box_height = int(stats[label, cv2.CC_STAT_HEIGHT])
        right, bottom = left + box_width, top + box_height
        pad = min(32, max(3, min(box_width, box_height) // 2))
        x0, y0 = max(0, left - pad), max(0, top - pad)
        x1, y1 = min(width, right + pad), min(height, bottom + pad)
        region = output[y0:y1, x0:x1]
        region_mask = pending[y0:y1, x0:x1]
        candidates = region[region_mask == 0]
        if len(candidates) < 16:
            continue
        medians = np.median(candidates, axis=0)
        deviations = np.std(candidates.astype(np.float32), axis=0)
        spread = float(np.std(deviations))
        threshold = 7.0 if spread > 1.0 else 10.0
        if float(np.max(deviations)) >= threshold:
            continue
        component = labels[top:bottom, left:right] == label
        target = output[top:bottom, left:right]
        target[component] = np.round(medians).astype(np.uint8)
        pending[top:bottom, left:right][component] = 0
    return output, pending


def _union_bounds(
    left: tuple[int, int, int, int], right: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    return (
        min(left[0], right[0]),
        min(left[1], right[1]),
        max(left[2], right[2]),
        max(left[3], right[3]),
    )


def _area(bounds: tuple[int, int, int, int]) -> int:
    return (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])


def _component_bounds_in(
    labels: np.ndarray, label: int, core: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    left, top, right, bottom = core
    region = labels[top:bottom, left:right] == label
    if not region.any():
        return None
    rows = np.flatnonzero(region.any(axis=1))
    columns = np.flatnonzero(region.any(axis=0))
    return (
        left + int(columns[0]),
        top + int(rows[0]),
        left + int(columns[-1]) + 1,
        top + int(rows[-1]) + 1,
    )
