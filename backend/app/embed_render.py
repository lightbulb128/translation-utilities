"""Compositing, text rendering and export for Step 5."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image

from . import embed_text, psd
from .embed_config import EmbedConfig
from .embed_store import EmbedPage, EmbedStore
from .models import EmbedPageDoc, EmbedTextLayer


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


def render_text(layer: EmbedTextLayer, config: EmbedConfig, cache_dir: Path | None) -> tuple[bytes, embed_text.TextLayout]:
    if config.text.font is None:
        raise RuntimeError("no CJK font configured; set text.font in embed.json")
    return embed_text.render_text_png(
        text=layer.text,
        font_size=layer.fontSize,
        line_height=layer.lineHeight,
        column_gap=layer.columnGap,
        color=layer.color,
        font_path=config.text.font,
        cache_dir=cache_dir,
    )


def _base_image(page: EmbedPage, gray: bool) -> Image.Image:
    with Image.open(page.path) as source:
        return source.convert("L" if gray else "RGB")


def _layer_alpha(layer_image: Image.Image, mask: Image.Image | None) -> Image.Image:
    alpha = layer_image.getchannel("A")
    if mask is not None:
        alpha = Image.composite(alpha, Image.new("L", alpha.size, 0), mask)
    return alpha


def _fit(image: Image.Image, layer) -> Image.Image:
    """Scale layer pixels to the rect the user dragged, if they differ."""
    if image.size == (layer.w, layer.h):
        return image
    return image.resize((layer.w, layer.h), Image.Resampling.LANCZOS)


def flatten(store: EmbedStore, page: EmbedPage, document: EmbedPageDoc, config: EmbedConfig) -> Image.Image:
    gray = is_gray_source(page.path)
    canvas = _base_image(page, gray)
    for layer in document.layers:
        if not layer.visible:
            continue
        if layer.kind == "raster":
            image = _fit(store.read_layer_image(page.id, layer), layer)
            mask = store.read_layer_mask(page.id, layer)
            if mask is not None:
                mask = _fit(mask, layer)
            alpha = _layer_alpha(image, mask)
            if gray:
                image = image.convert("L")
            canvas.paste(image.convert(canvas.mode), (layer.x, layer.y), alpha)
        else:
            data, _ = render_text(layer, config, store.text_cache_dir())
            image = Image.open(io.BytesIO(data)).convert("RGBA")
            alpha = _layer_alpha(image, None)
            if gray:
                image = image.convert("L")
            canvas.paste(image.convert(canvas.mode), (layer.x, layer.y), alpha)
    return canvas


def psd_layers(
    store: EmbedStore,
    page: EmbedPage,
    document: EmbedPageDoc,
    config: EmbedConfig,
    mode: int,
) -> list[psd.Layer]:
    layers: list[psd.Layer] = []
    base = _base_image(page, mode == psd.GRAY)
    base_rgba = np.asarray(base.convert("RGBA"))
    layers.append(psd.Layer(name="Background", left=0, top=0, rgba=base_rgba))

    for layer in document.layers:
        if layer.kind == "raster":
            image = _fit(store.read_layer_image(page.id, layer), layer)
            mask = store.read_layer_mask(page.id, layer)
            if mask is not None:
                mask = _fit(mask, layer)
            layers.append(
                psd.Layer(
                    name=layer.name or "Patch",
                    left=layer.x,
                    top=layer.y,
                    rgba=np.asarray(image),
                    mask=np.asarray(mask) if mask is not None else None,
                    visible=layer.visible,
                    opacity=round(layer.opacity * 255),
                )
            )
        else:
            data, metrics = render_text(layer, config, store.text_cache_dir())
            rgba = np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"))
            col_width = metrics.col_width
            origin_x = layer.x + metrics.width - col_width / 2.0
            origin_y = float(layer.y)
            frame = (
                -(metrics.width - col_width / 2.0),
                0.0,
                col_width / 2.0,
                float(metrics.height),
            )
            ink = (
                float(layer.x) - origin_x,
                float(layer.y) - origin_y,
                float(layer.x + metrics.width) - origin_x,
                float(layer.y + metrics.height) - origin_y,
            )
            info = psd.TextInfo(
                text=layer.text,
                font_name=config.text.postscript_name,
                font_size_px=layer.fontSize,
                color=embed_text.parse_color(layer.color),
                transform=(1.0, 0.0, 0.0, 1.0, origin_x, origin_y),
                color_type=0 if mode == psd.GRAY else 1,
                frame=frame,
                ink=ink,
                font_type=config.text.font_type,
                font_script=config.text.font_script,
                dpi=page.dpi or 72.0,
            )
            first_line = (layer.text.split("\n")[0] or "").strip()
            layers.append(
                psd.Layer(
                    name=(layer.name or first_line[:24] or "Text"),
                    left=layer.x,
                    top=layer.y,
                    rgba=rgba,
                    visible=layer.visible,
                    opacity=round(layer.opacity * 255),
                    text=info,
                )
            )
    return layers


def export_page(
    store: EmbedStore,
    page_id: str,
    config: EmbedConfig,
    fmt: str,
    *,
    overwrite: bool = False,
) -> dict:
    page = store.page(page_id)
    document = store.load_document(page_id)
    target = store.export_path(page_id, "psd" if fmt == "psd" else "png")
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target.name} already exists in {target.parent}")

    gray = is_gray_source(page.path)
    composite = flatten(store, page, document, config)
    target.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "psd":
        mode = psd.GRAY if gray else psd.RGB
        payload = psd.build_psd(
            width=page.width,
            height=page.height,
            mode=mode,
            dpi=page.dpi,
            layers=psd_layers(store, page, document, config, mode),
            composite=np.asarray(composite),
            txt2=psd.txt2_block(config.text.postscript_name) if config.text.include_text_engine else None,
        )
        temp = target.with_suffix(".tmp.psd")
        temp.write_bytes(payload)
        temp.replace(target)
    else:
        temp = target.with_suffix(".tmp.png")
        composite.save(temp, format="PNG", dpi=(page.dpi, page.dpi) if page.dpi else None)
        temp.replace(target)

    return {
        "path": str(target),
        "filename": target.name,
        "width": page.width,
        "height": page.height,
        "mode": "gray" if gray else "rgb",
        "layers": len(document.layers) + 1,
    }


def export_status(store: EmbedStore, page_ids: list[str], fmt: str) -> dict:
    suffix = "psd" if fmt == "psd" else "png"
    ids = [pid for pid in page_ids if pid in store.by_id] or [page.id for page in store.pages]
    names = [f"{store.export_path(pid, suffix).name}" for pid in ids]
    existing = [name for name in names if (store.export_dir / name).exists()]
    return {
        "dir": str(store.export_dir),
        "total": len(names),
        "existing": len(existing),
        "samples": existing[:3],
    }
