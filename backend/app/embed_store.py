"""Step 5 storage: page discovery from ``raw/``, layer sidecars and patches.

Layout on disk::

    embed/<pageId>.json                 layer stack (bottom -> top)
    embed/layers/<pageId>/<layer>.png   patch pixels
    embed/layers/<pageId>/<layer>.mask.png
    embed/export/<pageId>.psd | .png
"""

from __future__ import annotations

import math
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image

from . import imaging
from . import embed_text
from .models import (
    EmbedBox,
    EmbedLayer,
    EmbedPageDoc,
    EmbedPageInfo,
    EmbedRasterLayer,
    EmbedTextLayer,
    EmbedWorkspaceInfo,
    TranslateBubble,
    TranslatePageDoc,
)
from .workspace import IMAGE_EXTENSIONS, natural_key

PREVIEW_SIZES = {"thumb": 320, "mid": 1600, "hi": 3200}
DEFAULT_LINE_HEIGHT = 1.05
DEFAULT_COLUMN_GAP = 0.15
_write_locks: dict[str, threading.Lock] = {}
_write_locks_guard = threading.Lock()


class EmptyRawDirectoryError(Exception):
    """Raised when the required raw/ input directory has no usable images."""


@dataclass(frozen=True)
class EmbedPage:
    id: str
    name: str
    path: Path
    width: int
    height: int
    mode: str
    dpi: float | None


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value) or "page"


def new_layer_id(kind: str) -> str:
    return f"{kind}-{uuid.uuid4().hex[:8]}"


class EmbedStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.input_dir = self.root / "raw"
        self.output_dir = self.root / "embed"
        self.layer_root = self.output_dir / "layers"
        self.export_dir = self.output_dir / "export"
        self.cache_dir = self.root / ".cache" / "embed"
        self.translate_dir = self.root / "translate"
        self.pages = self._discover()
        self.by_id = {page.id: page for page in self.pages}

    # ------------------------------------------------------------ discovery

    def _discover(self) -> list[EmbedPage]:
        if not self.input_dir.is_dir():
            raise EmptyRawDirectoryError()
        resolved = self.input_dir.resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError("raw directory must be inside the workspace")

        pages: list[EmbedPage] = []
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
            pages.append(EmbedPage(page_id, path.name, path, width, height, mode, dpi))

        if not pages:
            raise EmptyRawDirectoryError()
        return pages

    def info(self) -> EmbedWorkspaceInfo:
        items: list[EmbedPageInfo] = []
        for page in self.pages:
            document = self.load_document(page.id)
            stat = page.path.stat()
            source_version = f"{stat.st_mtime_ns}-{stat.st_size}"
            translated = self._translated_bubbles(page.id)
            items.append(
                EmbedPageInfo(
                    id=page.id,
                    name=page.name,
                    width=page.width,
                    height=page.height,
                    dpi=page.dpi,
                    mode=page.mode,
                    sourceVersion=source_version,
                    hasDocument=self.document_path(page.id).is_file(),
                    layerCount=len(document.layers),
                    textCount=sum(1 for layer in document.layers if layer.kind == "text"),
                    patchCount=sum(1 for layer in document.layers if layer.kind == "raster"),
                    translatedCount=len(translated),
                    staleSource=bool(document.sourceVersion and document.sourceVersion != source_version),
                )
            )
        return EmbedWorkspaceInfo(
            root=str(self.root),
            inputDir=str(self.input_dir),
            outputDir=str(self.output_dir),
            pages=items,
        )

    def page(self, page_id: str) -> EmbedPage:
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
            raise ValueError("embed directory must be inside the workspace")
        return target

    def layer_dir(self, page_id: str) -> Path:
        self.page(page_id)
        target = self.layer_root / _safe_name(page_id)
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("layer directory must be inside the workspace")
        return target

    def layer_path(self, page_id: str, name: str) -> Path:
        target = self.layer_dir(page_id) / _safe_name(name)
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("layer asset must be inside the workspace")
        return target

    def raster_path(self, page_id: str, layer: EmbedRasterLayer) -> Path:
        return self.layer_path(page_id, layer.image)

    def mask_path(self, page_id: str, layer: EmbedRasterLayer) -> Path:
        return self.layer_path(page_id, layer.mask or f"{Path(layer.image).stem}.mask.png")

    def export_path(self, page_id: str, suffix: str) -> Path:
        self.page(page_id)
        return self.export_dir / f"{_safe_name(page_id)}.{suffix}"

    # ---------------------------------------------------------- documents

    def load_document(self, page_id: str) -> EmbedPageDoc:
        page = self.page(page_id)
        path = self.document_path(page_id)
        source_version = self.source_version(page_id)
        if not path.is_file():
            return EmbedPageDoc(pageId=page.id, sourceFile=page.name, sourceVersion=source_version)
        document = EmbedPageDoc.model_validate_json(path.read_text(encoding="utf-8"))
        if not document.sourceVersion:
            document.sourceVersion = source_version
        return document

    def save_document(self, page_id: str, document: EmbedPageDoc) -> None:
        page = self.page(page_id)
        if document.pageId != page.id or document.sourceFile != page.name:
            raise ValueError("embed page and source file must match")

        previous = self.load_document(page_id)
        previous_text = {
            layer.id: layer for layer in previous.layers if layer.kind == "text"
        }

        seen: set[str] = set()
        for layer in document.layers:
            if layer.id in seen:
                raise ValueError(f"duplicate layer id: {layer.id}")
            seen.add(layer.id)
            if layer.kind == "raster":
                if layer.x < 0 or layer.y < 0:
                    raise ValueError(f"layer {layer.id} starts outside the page")
                if layer.x + layer.w > page.width or layer.y + layer.h > page.height:
                    raise ValueError(f"layer {layer.id} extends past the page")
                if not self.raster_path(page_id, layer).is_file():
                    raise ValueError(f"layer {layer.id} has no pixel data")
                # The mask file is the source of truth: erase uploads write it directly,
                # so a stale client document must not clear it.
                mask_name = f"{Path(layer.image).stem}.mask.png"
                layer.mask = mask_name if self.layer_path(page_id, mask_name).is_file() else None
            else:
                if layer.x < 0 or layer.y < 0:
                    raise ValueError(f"layer {layer.id} starts outside the page")
                metrics = embed_text.layout_text(
                    layer.text, layer.fontSize, layer.lineHeight, layer.columnGap
                )
                before = previous_text.get(layer.id)
                if (
                    before is not None
                    and abs(before.w - metrics.width) >= 1
                    and layer.x == before.x
                ):
                    # Text blocks are anchored on their right edge so columns grow leftwards.
                    layer.x = max(0, before.x + before.w - metrics.width)
                layer.w, layer.h = metrics.width, metrics.height

        if not document.sourceVersion:
            document.sourceVersion = self.source_version(page_id)
        target = self.document_path(page_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = self._lock_for(target)
        with lock:
            self._atomic_write(target, document.model_dump_json(indent=2))

    # ------------------------------------------------------------- assets

    def write_patch(self, page_id: str, layer_id: str, data: bytes) -> str:
        target = self.layer_path(page_id, f"{layer_id}.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp.png")
        temp.write_bytes(data)
        temp.replace(target)
        return target.name

    def write_mask(self, page_id: str, layer_id: str, data: bytes) -> str:
        target = self.layer_path(page_id, f"{layer_id}.mask.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp.png")
        temp.write_bytes(data)
        temp.replace(target)
        return target.name

    def read_layer_image(self, page_id: str, layer: EmbedRasterLayer) -> Image.Image:
        path = self.raster_path(page_id, layer)
        if not path.is_file():
            raise KeyError(layer.id)
        return Image.open(path).convert("RGBA")

    def read_layer_mask(self, page_id: str, layer: EmbedRasterLayer) -> Optional[Image.Image]:
        if not layer.mask:
            return None
        path = self.layer_path(page_id, layer.mask)
        if not path.is_file():
            return None
        return Image.open(path).convert("L")

    # ---------------------------------------------------------- previews

    def preview_path(self, page_id: str, size: str) -> Path:
        page = self.page(page_id)
        long_edge = PREVIEW_SIZES.get(size)
        if long_edge is None:
            raise ValueError(f"unknown preview size {size}")
        stat = page.path.stat()
        return (
            self.cache_dir
            / "preview"
            / f"{_safe_name(page_id)}-{long_edge}-{stat.st_mtime_ns}-{stat.st_size}.jpg"
        )

    def ensure_preview(self, page_id: str, size: str) -> Path:
        target = self.preview_path(page_id, size)
        lock = self._lock_for(target)
        with lock:
            if target.is_file():
                return target
            page = self.page(page_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(page.path) as source:
                image = source.convert("L" if source.mode in ("1", "L", "LA") else "RGB")
                image.thumbnail((PREVIEW_SIZES[size], PREVIEW_SIZES[size]), Image.Resampling.LANCZOS)
                temp_name = ""
                try:
                    with tempfile.NamedTemporaryFile(
                        dir=target.parent,
                        suffix=".tmp.jpg",
                        delete=False,
                    ) as temp:
                        temp_name = temp.name
                    image.save(temp_name, format="JPEG", quality=88)
                    Path(temp_name).replace(target)
                finally:
                    if temp_name:
                        Path(temp_name).unlink(missing_ok=True)
        return target

    def text_cache_dir(self) -> Path:
        return self.cache_dir / "text"

    # -------------------------------------------------------- translation

    def _translated_bubbles(self, page_id: str) -> list[TranslateBubble]:
        path = self.translate_dir / f"{_safe_name(page_id)}.json"
        if not path.is_file():
            return []
        try:
            document = TranslatePageDoc.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [bubble for bubble in document.bubbles if bubble.translation.strip()]

    def seed_text_layers(self, page_id: str, *, font_size: float | None = None) -> list[EmbedTextLayer]:
        """Add a text layer for every translated bubble that has none yet."""
        document = self.load_document(page_id)
        known = {layer.bubbleId for layer in document.layers if layer.kind == "text"}
        created: list[EmbedTextLayer] = []
        for bubble in sorted(self._translated_bubbles(page_id), key=lambda item: item.order):
            if bubble.id in known:
                continue
            layer = fit_text_layer(
                bubble.translation,
                EmbedBox(x=bubble.box.x, y=bubble.box.y, w=bubble.box.w, h=bubble.box.h),
                bubble_id=bubble.id,
                font_size=font_size,
            )
            created.append(layer)
        if created:
            document.layers.extend(created)
            document.sourceVersion = self.source_version(page_id)
            self.save_document(page_id, document)
        return created

    # ------------------------------------------------------------- helpers

    @staticmethod
    def _lock_for(target: Path) -> threading.Lock:
        key = str(target)
        with _write_locks_guard:
            return _write_locks.setdefault(key, threading.Lock())

    @staticmethod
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


def fit_text_layer(
    text: str,
    box: EmbedBox,
    *,
    bubble_id: str | None = None,
    font_size: float | None = None,
) -> EmbedTextLayer:
    """Lay out ``text`` inside ``box``.

    With ``font_size`` the glyphs keep that size and the text is wrapped into the
    box's height; without it the size is searched so the block roughly fills the
    box.
    """
    cleaned = text.strip()
    length = max(1, len(cleaned.replace("\n", "")))
    line_height = DEFAULT_LINE_HEIGHT
    column_gap = DEFAULT_COLUMN_GAP
    if font_size is not None and font_size > 0:
        size = float(font_size)
    else:
        size = math.sqrt(max(1.0, box.w * box.h * 0.82) / (length * line_height * (1 + column_gap)))
        size = max(8.0, min(size, box.h))

    rows = 1
    width = height = 0
    for _ in range(16):
        row_height = size * line_height
        rows = max(1, int(box.h // row_height))
        columns = [cleaned[index : index + rows] for index in range(0, len(cleaned), rows)] or [""]
        width = math.ceil(len(columns) * size * (1 + column_gap))
        height = math.ceil(max(len(column) for column in columns) * row_height)
        if width <= box.w and height <= box.h:
            break
        if font_size is not None and font_size > 0:
            break  # a configured size wins over fitting
        size *= 0.92

    wrapped = "\n".join(cleaned[index : index + rows] for index in range(0, len(cleaned), rows))
    # Right-aligned in the box: vertical text reads from the right edge inwards.
    x = int(box.x + box.w - width)
    return EmbedTextLayer(
        id=new_layer_id("text"),
        name="",
        x=max(0, x),
        y=int(box.y),
        w=max(1, width),
        h=max(1, height),
        text=wrapped,
        fontSize=round(size, 2),
        lineHeight=line_height,
        columnGap=column_gap,
        bubbleId=bubble_id,
    )


def layer_bounds(layer: EmbedLayer) -> tuple[int, int, int, int]:
    return layer.x, layer.y, layer.x + layer.w, layer.y + layer.h
