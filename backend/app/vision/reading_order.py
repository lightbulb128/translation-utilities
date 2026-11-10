"""Geometric reading order for layout regions (right-to-left, top-to-bottom)."""

from __future__ import annotations

from collections.abc import Sequence

from .base import LayoutRegion

# A box at least this wide (page fraction) splits its group into horizontal slabs.
WIDE_BOX_FRACTION = 0.55
# Two boxes share a column when their x spans overlap this much of the narrower box.
COLUMN_OVERLAP = 0.5
# Panels whose vertical ranges overlap this much share one row.
PANEL_ROW_OVERLAP = 0.35
# Duplicate detections (same area, different class) merge above this IoU.
DUPLICATE_IOU = 0.75


def sort_regions(regions: Sequence[LayoutRegion], page_width: int) -> list[LayoutRegion]:
    """Order text regions the way Japanese manga is read.

    Panels are the primary structure: rows of panels read top to bottom, panels
    inside a row right to left, and text inside a panel right to left / top to
    bottom. Pages without panel detections fall back to page-wide columns, and a
    page-wide box (narration bar) starts a new slab so regions around it keep
    their order.
    """
    items = [item for item in regions if item.source != "panel"]
    panels = [item for item in regions if item.source == "panel"]
    if not items:
        return []
    if not panels:
        return _flow(items, page_width)

    buckets: dict[int, list[LayoutRegion]] = {id(panel): [] for panel in panels}
    unassigned: list[LayoutRegion] = []
    for item in items:
        owner = _owner_panel(item, panels)
        if owner is None:
            unassigned.append(item)
        else:
            buckets[id(owner)].append(item)

    ordered: list[LayoutRegion] = []
    for panel in _order_panels(panels):
        ordered.extend(_flow(buckets[id(panel)], page_width))
    ordered.extend(_flow(unassigned, page_width))
    return ordered


def dedupe_regions(regions: Sequence[LayoutRegion]) -> list[LayoutRegion]:
    """Drop duplicate class predictions over the same area, keeping the best score."""
    kept: list[LayoutRegion] = []
    for region in sorted(regions, key=lambda item: item.score, reverse=True):
        if any(_iou(region, other) >= DUPLICATE_IOU for other in kept):
            continue
        kept.append(region)
    return kept


def _flow(regions: Sequence[LayoutRegion], page_width: int) -> list[LayoutRegion]:
    if not regions:
        return []
    wide_limit = max(1, round(page_width * WIDE_BOX_FRACTION))
    wide = sorted((item for item in regions if item.w >= wide_limit), key=lambda item: item.y)
    narrow = [item for item in regions if item.w < wide_limit]
    if not wide:
        return _by_columns(narrow)

    slabs: list[list[LayoutRegion]] = [[] for _ in range(len(wide) + 1)]
    for region in narrow:
        center = region.y + region.h / 2
        index = sum(1 for anchor in wide if center > anchor.y + anchor.h / 2)
        slabs[index].append(region)

    ordered = _by_columns(slabs[0])
    for index, anchor in enumerate(wide):
        ordered.append(anchor)
        ordered.extend(_by_columns(slabs[index + 1]))
    return ordered


def _order_panels(panels: Sequence[LayoutRegion]) -> list[LayoutRegion]:
    """Rows top to bottom; inside a row right to left, then top to bottom."""
    rows: list[list[LayoutRegion]] = []
    for panel in sorted(panels, key=lambda item: (item.y, -item.x)):
        for row in rows:
            if any(_same_row(member, panel) for member in row):
                row.append(panel)
                break
        else:
            rows.append([panel])
    ordered: list[LayoutRegion] = []
    for row in rows:
        ordered.extend(sorted(row, key=lambda item: (-item.x, item.y)))
    return ordered


def _same_row(left: LayoutRegion, right: LayoutRegion) -> bool:
    overlap = min(left.y + left.h, right.y + right.h) - max(left.y, right.y)
    if overlap <= 0:
        return False
    return overlap > PANEL_ROW_OVERLAP * min(left.h, right.h)


def _owner_panel(region: LayoutRegion, panels: Sequence[LayoutRegion]) -> LayoutRegion | None:
    center_x = region.x + region.w / 2
    center_y = region.y + region.h / 2
    containing = [
        panel
        for panel in panels
        if panel.x <= center_x <= panel.x + panel.w and panel.y <= center_y <= panel.y + panel.h
    ]
    if containing:
        return min(containing, key=lambda panel: panel.w * panel.h)
    best: LayoutRegion | None = None
    best_area = 0
    for panel in panels:
        area = _intersection(region, panel)
        if area > best_area:
            best, best_area = panel, area
    return best


def _intersection(left: LayoutRegion, right: LayoutRegion) -> int:
    width = min(left.x + left.w, right.x + right.w) - max(left.x, right.x)
    height = min(left.y + left.h, right.y + right.h) - max(left.y, right.y)
    return max(0, width) * max(0, height)


def _by_columns(regions: Sequence[LayoutRegion]) -> list[LayoutRegion]:
    columns: list[list[LayoutRegion]] = []
    for region in sorted(regions, key=lambda item: (item.x, item.y)):
        for column in columns:
            if any(_shares_column(member, region) for member in column):
                column.append(region)
                break
        else:
            columns.append([region])
    columns.sort(key=lambda column: max(item.x + item.w for item in column), reverse=True)
    ordered: list[LayoutRegion] = []
    for column in columns:
        ordered.extend(sorted(column, key=lambda item: (item.y, -item.x)))
    return ordered


def _shares_column(left: LayoutRegion, right: LayoutRegion) -> bool:
    overlap = min(left.x + left.w, right.x + right.w) - max(left.x, right.x)
    if overlap <= 0:
        return False
    return overlap > COLUMN_OVERLAP * min(left.w, right.w)


def _iou(left: LayoutRegion, right: LayoutRegion) -> float:
    intersection = _intersection(left, right)
    if not intersection:
        return 0.0
    union = left.w * left.h + right.w * right.h - intersection
    return intersection / union if union else 0.0
