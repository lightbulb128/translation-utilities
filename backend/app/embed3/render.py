"""Compositing and PNG export for Embed v3."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from ..models import Embed3PageDoc


def is_gray_source(path: Path) -> bool:
    """True when the scan carries no meaningful colour."""
    with Image.open(path) as image:
        if image.mode in {"1", "L", "LA", "I", "I;16", "F"}:
            return True
        sample = image.convert("RGB").resize((96, 96))
    pixels = np.asarray(sample, dtype=np.float32) / 255.0
    high = pixels.max(axis=2)
    low = pixels.min(axis=2)
    saturation = np.where(high > 0.02, (high - low) / np.maximum(high, 1e-6), 0.0)
    return float((saturation < 0.1).mean()) > 0.98


def _alpha_with_opacity(image: Image.Image, opacity: float) -> Image.Image:
    alpha = image.getchannel("A")
    if opacity < 1.0:
        alpha = alpha.point(lambda value: int(round(value * opacity)))
    return alpha


def flatten(
    store, page, document: Embed3PageDoc, *, accepted_only: bool = False,
) -> tuple[Image.Image, bool]:
    """Composite the background, raster fills and visible text layers.

    ``accepted_only`` drops unaccepted lettering, which is what PNG export wants:
    the review copy stays complete in the editor, while the exported page ships
    only accepted text and the rest through LabelPlus.
    """
    gray = is_gray_source(page.path)
    filled = store.apply_fills(page.id, document)
    canvas = filled.convert("L" if gray else "RGB")
    rendered = False
    for layer in document.texts:
        if not layer.visible or not layer.text.strip():
            continue
        if accepted_only and not layer.accepted:
            continue
        if layer.needRender:
            store.render_layer(layer)
            rendered = True
        path = store.text_cache_path(layer.renderedKey)
        if not path.is_file():
            continue
        with Image.open(path) as source:
            image = source.convert("RGBA")
        alpha = _alpha_with_opacity(image, layer.opacity)
        offset_x = layer.anchorOffsetX if layer.anchorOffsetX is not None else image.width / 2.0
        offset_y = layer.anchorOffsetY if layer.anchorOffsetY is not None else 0.0
        left = int(round(layer.anchorX - offset_x))
        top = int(round(layer.y - offset_y))
        if gray:
            canvas.paste(image.convert("L"), (left, top), alpha)
        else:
            canvas.paste(image.convert("RGB"), (left, top), alpha)
    return canvas, rendered


def export_page(store, page_id: str) -> dict:
    page = store.page(page_id)
    document = store.load_document(page_id)
    # The layer opacity is an editing aid for comparing against the scan; exports
    # always bake the raster fills at 100 %. `model_copy(update=...)` keeps the
    # shared text layers, so a render performed here is still persisted below.
    export_document = document.model_copy(update={"rasterOpacity": 1.0})
    canvas, rendered = flatten(store, page, export_document, accepted_only=True)
    if rendered:
        store.save_document(page_id, document)
    target = store.export_path(page_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp.png")
    dpi = (page.dpi, page.dpi) if page.dpi else None
    canvas.save(temp, format="PNG", dpi=dpi)
    temp.replace(target)
    drawn = [
        layer for layer in document.texts
        if layer.visible and layer.text.strip() and layer.accepted
    ]
    return {
        "page": page_id,
        "path": str(target),
        "filename": target.name,
        "width": page.width,
        "height": page.height,
        "mode": "gray" if canvas.mode == "L" else "rgb",
        "texts": len(drawn),
        "unaccepted": store.unaccepted_count(page_id),
    }
