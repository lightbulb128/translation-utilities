"""Embed v3 storage: raw pages, page documents and caches.

Layout on disk::

    embed-v3/<pageId>.json                 document (fills, current selection, text)
    embed-v3/<pageId>.png                  exported page
    .cache/embed-v3/preview/               flattened raster previews (+ source)
    .cache/embed-v3/selection/             tinted selection overlays
    .cache/embed-v3/text/<key>.png         rendered text blocks
    .cache/embed-v3/fonts/                 font metadata and ASCII face copies
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
import numpy as np

from .. import imaging
from ..models import (
    Embed3PageDoc,
    Embed3PageInfo,
    Embed3SelectionOp,
    Embed3TextLayer,
    Embed3WorkspaceInfo,
    TranslatePageDoc,
)
from ..workspace import IMAGE_EXTENSIONS, natural_key
from . import raster
from . import text as text_engine
from .fonts import font_stamp, registry

PREVIEW_SIZES = {"thumb": 320, "mid": 1600, "hi": 3200}
SELECTION_VERSION = 1
_write_locks: dict[str, threading.Lock] = {}
_write_locks_guard = threading.Lock()
# Decoding a scan and replaying its fills costs ~0.3 s on a full page, and every
# selection preview needs the same pixels. Keep the last couple of pages.
COMPOSITE_CACHE_SIZE = 2
_composite_cache: dict[tuple[str, str], tuple[str, np.ndarray]] = {}
_composite_guard = threading.Lock()
# The canvas unions one operation at a time, so the accumulated mask of the
# previous selection is nearly always a prefix of the next one. Recomputing every
# bubble flood fill on each click made a six-bubble selection cost six fills.
_selection_cache: dict[tuple[str, str], tuple[str, list[str], np.ndarray]] = {}
_selection_guard = threading.Lock()
SELECTION_CACHE_SIZE = 2


class EmptyRawDirectoryError(Exception):
    """Raised when the required raw/ input directory has no usable images."""


@dataclass(frozen=True)
class Embed3Page:
    id: str
    name: str
    path: Path
    width: int
    height: int
    mode: str
    dpi: float | None


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value) or "page"


def new_fill_id() -> str:
    return f"fill-{uuid.uuid4().hex[:10]}"


def new_text_id() -> str:
    return f"text-{uuid.uuid4().hex[:10]}"


class Embed3Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.input_dir = self.root / "raw"
        self.output_dir = self.root / "embed-v3"
        self.cache_dir = self.root / ".cache" / "embed-v3"
        self.translate_dir = self.root / "translate"
        self.pages = self._discover()
        self.by_id = {page.id: page for page in self.pages}

    # ------------------------------------------------------------ discovery

    def _discover(self) -> list[Embed3Page]:
        if not self.input_dir.is_dir():
            raise EmptyRawDirectoryError()
        if not self.input_dir.resolve().is_relative_to(self.root):
            raise ValueError("raw directory must be inside the workspace")
        pages: list[Embed3Page] = []
        seen: set[str] = set()
        files = sorted(
            (
                path
                for path in self.input_dir.iterdir()
                if path.suffix.lower() in IMAGE_EXTENSIONS and path.is_file() and not path.is_symlink()
            ),
            key=lambda path: natural_key(path.name),
        )
        for path in files:
            page_id = path.stem
            while page_id in seen:
                page_id = f"{page_id}_"
            seen.add(page_id)
            try:
                width, height, mode, dpi = imaging.probe(path)
            except (OSError, ValueError):
                continue
            pages.append(Embed3Page(page_id, path.name, path, width, height, mode, dpi))
        if not pages:
            raise EmptyRawDirectoryError()
        return pages

    def info(self) -> Embed3WorkspaceInfo:
        items: list[Embed3PageInfo] = []
        for page in self.pages:
            document = self.load_document(page.id)
            version = self.source_version(page.id)
            translated = self.translated_bubbles(page.id)
            items.append(
                Embed3PageInfo(
                    id=page.id,
                    name=page.name,
                    width=page.width,
                    height=page.height,
                    dpi=page.dpi,
                    mode=page.mode,
                    sourceVersion=version,
                    hasDocument=self.document_path(page.id).is_file(),
                    fillCount=len(document.fills),
                    textCount=len(document.texts),
                    renderedCount=sum(1 for layer in document.texts if layer.text.strip() and not layer.needRender),
                    translatedCount=len(translated),
                    hasExport=self.export_path(page.id).is_file(),
                    staleSource=bool(document.sourceVersion and document.sourceVersion != version),
                )
            )
        return Embed3WorkspaceInfo(
            root=str(self.root),
            inputDir=str(self.input_dir),
            outputDir=str(self.output_dir),
            pages=items,
        )

    def page(self, page_id: str) -> Embed3Page:
        page = self.by_id.get(page_id)
        if page is None:
            raise KeyError(page_id)
        return page

    def source_version(self, page_id: str) -> str:
        stat = self.page(page_id).path.stat()
        return f"{stat.st_mtime_ns}-{stat.st_size}"

    # --------------------------------------------------------------- paths

    def document_path(self, page_id: str) -> Path:
        self.page(page_id)
        target = self.output_dir / f"{_safe_name(page_id)}.json"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("embed-v3 directory must be inside the workspace")
        return target

    def export_path(self, page_id: str) -> Path:
        self.page(page_id)
        return self.output_dir / f"{_safe_name(page_id)}.png"

    def text_cache_path(self, key: str) -> Path:
        target = self.cache_dir / "text" / f"{key}.png"
        if not target.resolve().is_relative_to(self.cache_dir.resolve()):
            raise ValueError("text cache must stay inside the workspace")
        return target

    def preview_path(self, page_id: str, size: str, version: str) -> Path:
        long_edge = PREVIEW_SIZES.get(size)
        if long_edge is None:
            raise ValueError(f"unknown preview size {size}")
        return self.cache_dir / "preview" / f"{_safe_name(page_id)}-{long_edge}-{version}.jpg"

    def selection_path(self, page_id: str, size: str, digest: str) -> Path:
        long_edge = PREVIEW_SIZES.get(size)
        if long_edge is None:
            raise ValueError(f"unknown preview size {size}")
        if not re.fullmatch(r"[0-9a-f]{8,64}", digest):
            raise ValueError("invalid selection hash")
        return self.cache_dir / "selection" / f"{_safe_name(page_id)}-{long_edge}-{digest}.png"

    # ----------------------------------------------------------- documents

    def load_document(self, page_id: str) -> Embed3PageDoc:
        page = self.page(page_id)
        path = self.document_path(page_id)
        if path.is_file():
            document = Embed3PageDoc.model_validate_json(path.read_text(encoding="utf-8"))
        else:
            document = Embed3PageDoc(pageId=page.id, sourceFile=page.name)
        if not document.sourceVersion:
            document.sourceVersion = self.source_version(page_id)
        for layer in document.texts:
            self.refresh_text_state(layer)
        return document

    def refresh_text_state(self, layer: Embed3TextLayer) -> None:
        try:
            font = registry.get(layer.fontId)
        except KeyError:
            layer.needRender = True
            return
        key = text_engine.text_key(layer, font_stamp(font))
        layer.needRender = (
            not layer.renderedKey
            or layer.renderedKey != key
            or not self.text_cache_path(key).is_file()
            or (
                bool(layer.rotation)
                and (layer.anchorOffsetX is None or layer.anchorOffsetY is None)
            )
        )

    def save_document(self, page_id: str, document: Embed3PageDoc) -> Embed3PageDoc:
        page = self.page(page_id)
        if document.pageId != page.id or document.sourceFile != page.name:
            raise ValueError("embed page and source file must match")
        seen: set[str] = set()
        for layer in document.texts:
            if not layer.id or layer.id in seen:
                raise ValueError(f"duplicate text layer id: {layer.id}")
            seen.add(layer.id)
        if not document.sourceVersion:
            document.sourceVersion = self.source_version(page_id)
        target = self.document_path(page_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = document.model_dump_json(
            indent=2,
            exclude={"texts": {"__all__": {"needRender"}}},
        )
        with _lock_for(target):
            _atomic_write(target, payload)
        return self.load_document(page_id)

    # ---------------------------------------------------------- translation

    def translated_bubbles(self, page_id: str) -> list:
        path = self.translate_dir / f"{_safe_name(page_id)}.json"
        if not path.is_file():
            return []
        try:
            document = TranslatePageDoc.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [bubble for bubble in document.bubbles if bubble.translation.strip()]

    def import_texts(self, page_id: str, request) -> tuple[list[str], list[str], Embed3PageDoc]:
        document = self.load_document(page_id)
        existing_by_bubble = {
            layer.bubbleId: layer for layer in document.texts if layer.bubbleId
        }
        created: list[str] = []
        updated: list[str] = []
        for bubble in sorted(self.translated_bubbles(page_id), key=lambda item: item.order):
            text = bubble.translation.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
            if not text.strip():
                continue
            existing = existing_by_bubble.get(bubble.id)
            if existing is not None and not request.overwrite:
                continue
            if existing is None:
                existing = Embed3TextLayer(
                    id=new_text_id(),
                    anchorX=bubble.box.x + bubble.box.w / 2.0,
                    y=float(bubble.box.y),
                    bubbleId=bubble.id,
                )
                document.texts.append(existing)
                created.append(existing.id)
            else:
                updated.append(existing.id)
            existing.text = text
            existing.fontId = request.fontId
            existing.fontSize = request.fontSize
            existing.color = request.color
            existing.vertical = request.vertical
            existing.rotation = request.rotation
            existing.features = list(request.features)
            existing.lineHeight = request.lineHeight
            existing.letterSpacing = request.letterSpacing
            existing.borders = list(request.borders)
            self.render_layer(existing)
        return created, updated, self.save_document(page_id, document)

    # --------------------------------------------------------------- text

    def render_layer(self, layer: Embed3TextLayer) -> Embed3TextLayer:
        face = registry.face(layer.fontId)
        # Keep only features this face actually implements; unsupported tags are
        # silently ignored by HarfBuzz but would confuse the inspector.
        supported = set(face.info.features)
        layer.features = [tag for tag in layer.features if tag in supported]
        block = text_engine.render(
            face,
            layer.text,
            size=layer.fontSize,
            vertical=layer.vertical,
            features=layer.features,
            line_height=layer.lineHeight,
            letter_spacing=layer.letterSpacing,
            color=layer.color,
            borders=[(border.color, border.width) for border in layer.borders],
            rotation=layer.rotation,
        )
        key = text_engine.text_key(layer, font_stamp(face.info))
        target = self.text_cache_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock_for(target):
            if not target.is_file():
                temp = target.with_suffix(".tmp.png")
                block.image.save(temp, format="PNG")
                temp.replace(target)
        layer.renderedKey = key
        layer.w = block.width
        layer.h = block.height
        layer.anchorOffsetX = block.anchor_x
        layer.anchorOffsetY = block.anchor_y
        layer.needRender = False
        return layer

    def render_text(self, page_id: str, layer_id: str) -> tuple[Embed3PageDoc, Embed3TextLayer]:
        document = self.load_document(page_id)
        layer = next((item for item in document.texts if item.id == layer_id), None)
        if layer is None:
            raise KeyError(layer_id)
        self.render_layer(layer)
        return self.save_document(page_id, document), layer

    def text_image_path(self, page_id: str, layer_id: str) -> Path:
        document = self.load_document(page_id)
        layer = next((item for item in document.texts if item.id == layer_id), None)
        if layer is None:
            raise KeyError(layer_id)
        if not layer.renderedKey:
            raise KeyError(layer_id)
        path = self.text_cache_path(layer.renderedKey)
        if not path.is_file():
            raise KeyError(layer_id)
        return path

    # ------------------------------------------------------------- pixels

    def base_image(self, page_id: str) -> Image.Image:
        page = self.page(page_id)
        with Image.open(page.path) as source:
            return source.convert("RGB")

    def apply_fills(self, page_id: str, document: Embed3PageDoc | None = None) -> Image.Image:
        return Image.fromarray(self.composite_array(page_id, document), "RGB")

    def composite_signature(self, page_id: str, document: Embed3PageDoc) -> str:
        return f"{self.source_version(page_id)}:{self.fills_signature(document)}"

    def composite_array(
        self, page_id: str, document: Embed3PageDoc | None = None
    ) -> np.ndarray:
        """Source pixels with the raster fills replayed, memoised per page.

        Selection previews, raster previews and export all need the same pixels;
        decoding the scan and replaying every fill again for each selection click
        is what made the canvas feel slow.
        """
        document = document or self.load_document(page_id)
        signature = self.composite_signature(page_id, document)
        key = (str(self.root), page_id)
        with _composite_guard:
            cached = _composite_cache.get(key)
            if cached is not None and cached[0] == signature:
                return cached[1]
        pixels = raster.fill_array(
            self.base_image(page_id),
            document.fills,
            opacity=document.rasterOpacity,
        )
        pixels.flags.writeable = False
        with _composite_guard:
            _composite_cache.pop(key, None)
            _composite_cache[key] = (signature, pixels)
            while len(_composite_cache) > COMPOSITE_CACHE_SIZE:
                _composite_cache.pop(next(iter(_composite_cache)))
        return pixels

    def selection_mask(
        self,
        page_id: str,
        document: Embed3PageDoc,
        selection: list[Embed3SelectionOp],
    ) -> np.ndarray:
        """Accumulated selection mask, reusing the previous one when it is a prefix.

        Union/subtract clicks append one operation at a time, so only the new
        operation has to be rasterised; anything else (undo, another page, a
        changed raster layer) falls back to a full rebuild.
        """
        image = self.composite_array(page_id, document)
        signature = self.composite_signature(page_id, document)
        keys = [json.dumps(op.model_dump(mode="json"), sort_keys=True) for op in selection]
        key = (str(self.root), page_id)
        with _selection_guard:
            cached = _selection_cache.get(key)
        if cached is not None and cached[0] == signature:
            previous_keys, previous_mask = cached[1], cached[2]
            if previous_keys == keys:
                return previous_mask
            if len(keys) == len(previous_keys) + 1 and previous_keys == keys[:-1]:
                step = raster.op_mask(image, selection[-1])
                mask = previous_mask.copy()
                if selection[-1].subtract:
                    mask &= ~step
                else:
                    mask |= step
                self._remember_selection(key, signature, keys, mask)
                return mask
        mask = raster.selection_mask(image, selection)
        self._remember_selection(key, signature, keys, mask)
        return mask

    def _remember_selection(
        self, key: tuple[str, str], signature: str, keys: list[str], mask: np.ndarray
    ) -> None:
        mask.flags.writeable = False
        with _selection_guard:
            _selection_cache.pop(key, None)
            _selection_cache[key] = (signature, keys, mask)
            while len(_selection_cache) > SELECTION_CACHE_SIZE:
                _selection_cache.pop(next(iter(_selection_cache)))

    @staticmethod
    def fills_signature(document: Embed3PageDoc) -> str:
        payload = json.dumps(
            {
                "opacity": round(float(document.rasterOpacity), 4),
                "fills": [fill.model_dump(mode="json") for fill in document.fills],
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]

    def ensure_preview(self, page_id: str, size: str, *, source_only: bool = False) -> Path:
        document = self.load_document(page_id)
        version = self.source_version(page_id)
        if source_only:
            digest = hashlib.sha1(f"source:{version}".encode("utf-8")).hexdigest()[:16]
        else:
            digest = hashlib.sha1(
                f"{version}:{self.fills_signature(document)}".encode("utf-8")
            ).hexdigest()[:16]
        target = self.preview_path(page_id, size, digest)
        with _lock_for(target):
            if target.is_file():
                return target
            target.parent.mkdir(parents=True, exist_ok=True)
            if source_only:
                image = self.base_image(page_id)
            else:
                # `copy` keeps Pillow's in-place thumbnail away from the cached pixels.
                image = Image.fromarray(self.composite_array(page_id, document).copy(), "RGB")
            image.thumbnail(
                (PREVIEW_SIZES[size], PREVIEW_SIZES[size]),
                Image.Resampling.LANCZOS,
            )
            temp = target.with_suffix(".tmp.jpg")
            image.save(temp, format="JPEG", quality=88)
            temp.replace(target)
        return target

    def selection_preview(
        self,
        page_id: str,
        selection: list[Embed3SelectionOp],
        size: str,
    ) -> tuple[Path, float, int]:
        document = self.load_document(page_id)
        digest = hashlib.sha1(
            (
                f"{SELECTION_VERSION}:{self.source_version(page_id)}:"
                f"{self.fills_signature(document)}:"
                + json.dumps([op.model_dump(mode="json") for op in selection], sort_keys=True)
            ).encode("utf-8")
        ).hexdigest()[:20]
        target = self.selection_path(page_id, size, digest)
        stats_file = target.with_suffix(".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock_for(target):
            if target.is_file() and stats_file.is_file():
                try:
                    stats = json.loads(stats_file.read_text(encoding="utf-8"))
                    return target, float(stats["coverage"]), int(stats["pixels"])
                except (OSError, ValueError, KeyError):
                    pass
            mask = self.selection_mask(page_id, document, selection)
            overlay, coverage, pixels, _width, _height = raster.overlay_from_mask(
                mask, PREVIEW_SIZES[size]
            )
            if not target.is_file():
                temp = target.with_suffix(".tmp.png")
                overlay.save(temp, format="PNG")
                temp.replace(target)
            stats_file.write_text(
                json.dumps({"coverage": coverage, "pixels": pixels}), encoding="utf-8"
            )
        return target, coverage, pixels

    # ------------------------------------------------------------- export

    def export_status(self, page_ids: list[str]) -> dict:
        ids = [pid for pid in page_ids if pid in self.by_id] or [page.id for page in self.pages]
        names = [self.export_path(pid).name for pid in ids]
        existing = [name for name in names if (self.output_dir / name).exists()]
        return {
            "dir": str(self.output_dir),
            "total": len(names),
            "existing": len(existing),
            "samples": existing[:3],
        }


def _lock_for(target: Path) -> threading.Lock:
    key = str(target)
    with _write_locks_guard:
        return _write_locks.setdefault(key, threading.Lock())


def _atomic_write(target: Path, content: str) -> None:
    temp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp:
            temp_name = temp.name
            temp.write(content)
            temp.flush()
        Path(temp_name).replace(target)
    finally:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)
