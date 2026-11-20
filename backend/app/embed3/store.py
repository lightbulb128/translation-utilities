"""Embed v3 storage: raw pages, page documents and caches.

Layout on disk::

    embed-v3/<pageId>.json                 document (fills, current selection, text)
    embed-v3/<pageId>.png                  exported page
    .cache/embed-v3/preview/               flattened raster previews (+ source)
    .cache/embed-v3/selection/             tinted selection overlays
    .cache/embed-v3/text/<key>.png         rendered text blocks
    <repo>/.state/cache/embed-v3/fonts/    shared font metadata and ASCII face copies
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw
import cv2
import numpy as np

from .. import imaging
from ..inpaint import config as inpaint_config
from ..inpaint import registry as inpaint_registry
from ..models import (
    Embed3PageDoc,
    Embed3FillOp,
    Embed3ImportRequest,
    Embed3ImportResult,
    Embed3ImportEntry,
    Embed3ImportChoice,
    Embed3PatchAsset,
    Embed3SelectionSource,
    Embed3PageInfo,
    Embed3SelectionOp,
    Embed3TextLayer,
    Embed3WorkspaceInfo,
    TranslatePageDoc,
    TranslateMaskAsset,
)
from ..workspace import IMAGE_EXTENSIONS, natural_key
from . import raster
from . import text as text_engine
from . import smart
from . import generate
from . import render as render_page
from .fonts import font_stamp, registry

PREVIEW_SIZES = {"thumb": 320, "mid": 1600, "hi": 3200}
SELECTION_VERSION = 1
RASTER_PREVIEW_VERSION = 1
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


def clear_workspace_memory(root: Path) -> None:
    for cache, guard in ((_composite_cache, _composite_guard), (_selection_cache, _selection_guard)):
        with guard:
            for key in list(cache):
                if key[0] == str(root):
                    del cache[key]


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
        if not re.fullmatch(r"[0-9a-f]{20}", key):
            raise ValueError("invalid rendered text key")
        target = self.cache_dir / "text" / f"{key}.png"
        if not target.resolve().is_relative_to(self.cache_dir.resolve()):
            raise ValueError("text cache must stay inside the workspace")
        return target

    def mask_asset_path(self, key: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("invalid mask asset key")
        target = self.output_dir / "masks" / f"{key}.png"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("mask assets must stay inside the workspace")
        return target

    def save_mask(self, mask: np.ndarray, x: int, y: int) -> Embed3SelectionOp:
        rows, cols = np.nonzero(mask)
        if not len(rows):
            raise ValueError("cannot save an empty cleanup mask")
        left, top = int(cols.min()), int(rows.min())
        patch = mask[top:int(rows.max()) + 1, left:int(cols.max()) + 1]
        key = hashlib.sha256(str(patch.shape).encode() + np.packbits(patch).tobytes()).hexdigest()
        target = self.mask_asset_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock_for(target):
            if not target.is_file():
                image = Image.fromarray(patch.astype(np.uint8) * 255).convert("1")
                with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".png", delete=False) as temp:
                    name = Path(temp.name)
                try:
                    image.save(name, format="PNG")
                    name.replace(target)
                finally:
                    name.unlink(missing_ok=True)
        return Embed3SelectionOp(kind="mask", mask=key, x=x + left, y=y + top, w=patch.shape[1], h=patch.shape[0])

    def load_mask(self, key: str) -> np.ndarray:
        with Image.open(self.mask_asset_path(key)) as image:
            mask = np.asarray(image.convert("L")) > 0
        actual = hashlib.sha256(str(mask.shape).encode() + np.packbits(mask).tobytes()).hexdigest()
        if actual != key:
            raise ValueError("saved cleanup mask is corrupt")
        return mask

    def patch_asset_path(self, key: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("invalid patch asset key")
        target = self.output_dir / "patches" / f"{key}.png"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("patch assets must stay inside the workspace")
        return target

    def save_patch(
        self, rgba: np.ndarray, x: int, y: int, model: str, seed: int,
    ) -> Embed3PatchAsset:
        key = hashlib.sha256(str(rgba.shape).encode() + rgba.tobytes()).hexdigest()
        target = self.patch_asset_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock_for(target):
            if not target.is_file():
                with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".png", delete=False) as temp:
                    name = Path(temp.name)
                try:
                    Image.fromarray(rgba).save(name, format="PNG")
                    name.replace(target)
                finally:
                    name.unlink(missing_ok=True)
        return Embed3PatchAsset.model_validate({
            "key": key, "x": x, "y": y, "w": rgba.shape[1], "h": rgba.shape[0],
            "model": model, "seed": seed,
        })

    def load_patch(self, key: str) -> np.ndarray:
        with Image.open(self.patch_asset_path(key)) as image:
            rgba = np.asarray(image.convert("RGBA"))
        actual = hashlib.sha256(str(rgba.shape).encode() + rgba.tobytes()).hexdigest()
        if actual != key:
            raise ValueError("saved cleanup patch is corrupt")
        return rgba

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
        document.rasterVersion = hashlib.sha256(
            self.composite_signature(page_id, document).encode("utf-8")
        ).hexdigest()[:20]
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
        self.validate_selections(document)
        if not document.sourceVersion:
            document.sourceVersion = self.source_version(page_id)
        target = self.document_path(page_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = document.model_dump_json(
            indent=2,
            exclude={"rasterVersion": True, "texts": {"__all__": {"needRender"}}},
        )
        with _lock_for(target):
            _atomic_write(target, payload)
        return self.load_document(page_id)

    def validate_selections(self, document: Embed3PageDoc) -> None:
        page = self.page(document.pageId)
        for fill in document.fills:
            if fill.erase and not fill.selection:
                raise ValueError("erase fills require a selection")
            if fill.patch is not None:
                patch = fill.patch
                rgba = self.load_patch(patch.key)
                if rgba.shape != (patch.h, patch.w, 4):
                    raise ValueError("saved patch dimensions do not match its metadata")
                if patch.x + patch.w > page.width or patch.y + patch.h > page.height:
                    raise ValueError("saved patch is outside the source page")
        for op in [
            *document.selection, *(op for fill in document.fills for op in fill.selection),
            *(op for layer in document.texts for source in layer.selections for op in source.selection),
        ]:
            if op.kind == "mask" and op.mask is not None:
                with Image.open(self.mask_asset_path(op.mask)) as mask:
                    if mask.size != (op.w, op.h):
                        raise ValueError("saved mask dimensions do not match the selection")

    # ---------------------------------------------------------- translation

    def translated_bubbles(self, page_id: str) -> list:
        document = self.translation_document(page_id)
        return [bubble for bubble in document.bubbles if bubble.translation.strip()] if document else []

    def translation_document(self, page_id: str) -> TranslatePageDoc | None:
        self.page(page_id)
        path = self.translate_dir / f"{_safe_name(page_id)}.json"
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("translation documents must stay inside the workspace")
        if not path.is_file():
            return None
        return TranslatePageDoc.model_validate_json(path.read_text(encoding="utf-8"))

    def _detection_mask(
        self, asset: TranslateMaskAsset | None, bounds: tuple[int, int, int, int], page: Embed3Page,
    ) -> np.ndarray | None:
        if asset is None:
            return None
        path = self.translate_dir / asset.file
        if not path.resolve().is_relative_to(self.translate_dir.resolve()) or not path.resolve().is_relative_to(self.root):
            raise ValueError("detection mask must stay inside the workspace translation directory")
        with Image.open(path) as image:
            if image.size != (asset.width, asset.height):
                raise ValueError("detection mask dimensions do not match its metadata")
            x, y, right, bottom = bounds
            extent = (x * asset.width / page.width, y * asset.height / page.height,
                      right * asset.width / page.width, bottom * asset.height / page.height)
            crop = image.convert("L").transform(
                (right - x, bottom - y), Image.Transform.EXTENT, extent, Image.Resampling.NEAREST,
            )
        return np.asarray(crop) > 0

    def prepare_import(self, page_id: str, request: Embed3ImportRequest) -> Embed3ImportResult:
        page = self.page(page_id)
        version = self.source_version(page_id)
        document_version = self.document_version(page_id)
        document = self.load_document(page_id)
        if self.document_version(page_id) != document_version:
            raise ValueError("embedding edits changed while preparing the import")
        translation = self.translation_document(page_id)
        result = Embed3ImportResult(created=[], updated=[], document=document)
        if translation is None:
            raise ValueError("this page has no translation document")
        if translation.pageId != page_id or translation.sourceFile != page.name:
            raise ValueError("translation page and source file must match")
        if translation.sourceVersion and translation.sourceVersion != version:
            raise ValueError("translation source has changed; review or re-detect the page before importing")
        if document.sourceVersion != version:
            raise ValueError("embedding source has changed; reopen and review the document before importing")
        mask_stamps = self.import_mask_stamps(translation)
        face = registry.face(request.fontId)
        pixels = np.asarray(self.base_image(page_id))
        existing_by_bubble = {
            layer.bubbleId: layer for layer in document.texts if layer.bubbleId
        }
        for bubble in sorted(translation.bubbles, key=lambda item: item.order):
            if not bubble.translation.strip():
                continue
            existing = existing_by_bubble.get(bubble.id)
            if existing is not None and not request.overwrite:
                continue
            box = bubble.box
            pad_x, pad_y = max(8, box.w // 2), max(8, box.h // 2)
            bounds = (max(0, box.x - pad_x), max(0, box.y - pad_y),
                      min(page.width, box.x + box.w + pad_x), min(page.height, box.y + box.h + pad_y))
            if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                raise ValueError(f"translation region {bubble.id} is outside the source page")
            detection = bubble.detection
            valid = detection is not None and detection.sourceVersion == version and detection.box == box
            text_assets = self.detection_assets(detection, "text") if valid else []
            balloon_assets = self.detection_assets(detection, "bubble") if valid else []
            if not valid:
                result.warnings.append(f"{bubble.order + 1}: No current instance association; only box-based cleanup is available.")
            shared = bool(balloon_assets and sum(
                any(asset in self.detection_assets(other.detection, "bubble") for asset in balloon_assets)
                for other in translation.bubbles
            ) > 1)
            layer_id = existing.id if existing else new_text_id()
            sources = [Embed3SelectionSource(
                id=f"{layer_id}:box", kind="box", name="Text bounding box",
                selection=[Embed3SelectionOp(kind="rect", **box.model_dump())],
            )]
            for kind, assets in (("text", text_assets), ("bubble", balloon_assets)):
                for index, asset in enumerate(assets):
                    op = self.snapshot_detection_mask(asset, page)
                    if op is not None:
                        sources.append(Embed3SelectionSource(
                            id=f"{layer_id}:{kind}:{index}", kind=kind,
                            name=("Detected text area" if kind == "text" else "Detected balloon (may include outline)")
                                 + (f" {index + 1}" if len(assets) > 1 else ""),
                            selection=[op],
                        ))
            basic = smart.basic_text(face, bubble, request.lineHeight)
            basic.id = layer_id
            basic.selections = sources
            entry = Embed3ImportEntry(id=bubble.id, order=bubble.order, kind=bubble.kind, basic=basic)
            if bubble.kind == "inside_bubble":
                analysis = smart.analyse(
                    pixels[bounds[1]:bounds[3], bounds[0]:bounds[2]], bubble, bounds[0], bounds[1],
                    self.union_detection_masks(text_assets, bounds, page),
                    self.union_detection_masks(balloon_assets, bounds, page),
                    shared_balloon=shared,
                    line_height=request.lineHeight,
                )
                entry.analyzed = smart.fit_text(face, bubble, analysis)
                entry.analyzed.id = layer_id
                entry.analyzed.selections = sources
                entry.warnings.extend(analysis.warnings)
                if analysis.removal is not None:
                    # Do not let an independent cleanup operation erase another entry.
                    conflict = False
                    for other in translation.bubbles:
                        if other.id == bubble.id:
                            continue
                        other_box = other.box
                        x0, y0 = max(0, other_box.x - bounds[0]), max(0, other_box.y - bounds[1])
                        x1 = min(analysis.removal.shape[1], other_box.x + other_box.w - bounds[0])
                        y1 = min(analysis.removal.shape[0], other_box.y + other_box.h - bounds[1])
                        if x1 > x0 and y1 > y0 and analysis.removal[y0:y1, x0:x1].any():
                            conflict = True
                            break
                    if conflict:
                        entry.warnings.append("No automatic cleanup: removal overlaps another text entry.")
                    else:
                        selection = self.save_mask(analysis.removal, analysis.x, analysis.y)
                        sources.append(Embed3SelectionSource(
                            id=f"{layer_id}:cleanup", kind="cleanup", name="Suggested cleanup",
                            selection=[selection],
                        ))
                        entry.cleanup = Embed3FillOp(
                            id=new_fill_id(), color=analysis.background,
                            selection=[selection], bubbleId=bubble.id,
                        )
            if abs(box.h - box.w) <= max(box.h, box.w) * 0.15:
                entry.warnings.append("Bounding box orientation is ambiguous; basic layout uses its aspect ratio.")
            basic.selections = list(sources)
            if entry.analyzed is not None:
                entry.analyzed.selections = list(sources)
            proposed = entry.analyzed or basic
            if existing:
                for variant in (basic, entry.analyzed):
                    if variant is not None:
                        variant.name, variant.visible, variant.opacity = existing.name, existing.visible, existing.opacity
                document.texts[document.texts.index(existing)] = proposed
                result.updated.append(proposed.id)
            else:
                document.texts.append(proposed)
                result.created.append(proposed.id)
            self.render_layer(basic)
            if entry.analyzed is not None:
                self.render_layer(entry.analyzed)
            result.entries.append(entry)
            result.warnings.extend(f"{bubble.order + 1}: {warning}" for warning in entry.warnings)
            if entry.cleanup is not None:
                result.cleanup.append(entry.cleanup)
        if self.source_version(page_id) != version:
            raise ValueError("source changed while preparing the import")
        if self.import_mask_stamps(translation) != mask_stamps:
            raise ValueError("detection masks changed while preparing the import")
        if request.preview:
            result.previewUrl = self.import_preview(page_id, document)
            with_cleanup = document.model_copy(deep=True)
            with_cleanup.fills.extend(result.cleanup)
            result.cleanupPreviewUrl = self.import_preview(page_id, with_cleanup)
        payload = json.dumps({
            "base": document_version,
            "baseDocument": self.load_document(page_id).model_dump(mode="json"),
            "font": [request.fontId, font_stamp(face.info)],
            "translation": translation.model_dump(mode="json"),
            "maskStamps": mask_stamps,
            "result": result.model_dump(mode="json"),
        }, sort_keys=True, ensure_ascii=False)
        result.token = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        path = self.import_asset_path(result.token, "json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock_for(path):
            _atomic_write(path, payload)
        return result

    def import_mask_stamps(self, translation: TranslatePageDoc) -> dict[str, str]:
        stamps = {}
        for bubble in translation.bubbles:
            for kind in ("text", "bubble"):
                for asset in self.detection_assets(bubble.detection, kind):
                    path = self.translate_dir / asset.file
                    if not path.resolve().is_relative_to(self.translate_dir.resolve()) or not path.resolve().is_relative_to(self.root):
                        raise ValueError("detection mask must stay inside the workspace")
                    stat = path.stat()
                    stamps[asset.file] = f"{stat.st_mtime_ns}-{stat.st_size}"
        return stamps

    @staticmethod
    def detection_assets(detection, kind: str) -> list[TranslateMaskAsset]:
        if detection is None:
            return []
        assets = [*getattr(detection, f"{kind}Masks")]
        legacy = getattr(detection, f"{kind}Mask")
        if legacy is not None and legacy not in assets:
            assets.insert(0, legacy)
        return assets

    def union_detection_masks(
        self, assets: list[TranslateMaskAsset], bounds: tuple[int, int, int, int], page: Embed3Page,
    ) -> np.ndarray | None:
        union = None
        for asset in assets:
            mask = self._detection_mask(asset, bounds, page)
            if union is None:
                union = mask
            else:
                union |= mask
        return union

    def snapshot_detection_mask(self, asset: TranslateMaskAsset, page: Embed3Page) -> Embed3SelectionOp | None:
        path = self.translate_dir / asset.file
        if not path.resolve().is_relative_to(self.translate_dir.resolve()) or not path.resolve().is_relative_to(self.root):
            raise ValueError("detection mask must stay inside the workspace translation directory")
        with Image.open(path) as image:
            extent = image.convert("L").getbbox()
        if extent is None:
            return None
        bounds = (
            max(0, math.floor(extent[0] * page.width / asset.width) - 1),
            max(0, math.floor(extent[1] * page.height / asset.height) - 1),
            min(page.width, math.ceil(extent[2] * page.width / asset.width) + 1),
            min(page.height, math.ceil(extent[3] * page.height / asset.height) + 1),
        )
        mask = self._detection_mask(asset, bounds, page)
        if mask is None or not mask.any():
            return None
        return self.save_mask(mask, bounds[0], bounds[1])

    def document_version(self, page_id: str) -> str:
        path = self.document_path(page_id)
        return hashlib.sha256(path.read_bytes() if path.is_file() else b"").hexdigest()

    def import_asset_path(self, key: str, extension: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", key) or extension not in {"json", "jpg"}:
            raise ValueError("invalid import preview key")
        path = self.cache_dir / "import" / f"{key}.{extension}"
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("import previews must stay inside the workspace")
        return path

    def import_preview(
        self, page_id: str, document: Embed3PageDoc, tint: list[Embed3FillOp] | None = None,
        highlight: list[int] | None = None,
    ) -> str:
        signature = document.model_dump_json() + json.dumps(
            [[fill.model_dump(mode="json") for fill in tint or []], highlight], sort_keys=True,
        )
        key = hashlib.sha256(signature.encode("utf-8")).hexdigest()
        path = self.import_asset_path(key, "jpg")
        with _lock_for(path):
            if not path.is_file():
                image, _rendered = render_page.flatten(self, self.page(page_id), document)
                if tint:
                    mask = np.zeros((image.height, image.width), dtype=bool)
                    pixels = self.composite_array(page_id, document)
                    for fill in tint:
                        mask |= raster.selection_mask(pixels, fill.selection, self.load_mask)
                    overlay, *_ = raster.overlay_from_mask(mask, max(image.size))
                    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
                image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                if highlight:
                    image = image.convert("RGB")
                    page = self.page(page_id)
                    sx, sy = image.width / page.width, image.height / page.height
                    x, y, w, h = highlight
                    ImageDraw.Draw(image).rectangle(
                        (x * sx, y * sy, (x + w) * sx, (y + h) * sy), outline="#3884ff", width=2,
                    )
                path.parent.mkdir(parents=True, exist_ok=True)
                temp = path.with_suffix(".tmp.jpg")
                image.save(temp, format="JPEG", quality=90)
                temp.replace(path)
        return f"/api/embed3/import-preview/{key}.jpg"

    def load_import_proposal(self, page_id: str, token: str) -> tuple[dict, Embed3ImportResult]:
        payload = self.import_asset_path(token, "json").read_text(encoding="utf-8")
        if hashlib.sha256(payload.encode("utf-8")).hexdigest() != token:
            raise ValueError("import proposal is corrupt")
        proposal = json.loads(payload)
        result = Embed3ImportResult.model_validate(proposal["result"])
        if result.document.pageId != page_id:
            raise ValueError("import proposal belongs to another page")
        if self.source_version(page_id) != result.document.sourceVersion:
            raise ValueError("source changed; prepare a new import preview")
        translation = self.translation_document(page_id)
        if translation is None or translation.model_dump(mode="json") != proposal["translation"]:
            raise ValueError("translations changed; prepare a new import preview")
        if "maskStamps" in proposal and self.import_mask_stamps(translation) != proposal["maskStamps"]:
            raise ValueError("detection masks changed; prepare a new import preview")
        font_id, stamp = proposal["font"]
        if font_stamp(registry.get(font_id)) != stamp:
            raise ValueError("font changed; prepare a new import preview")
        if self.document_version(page_id) != proposal["base"]:
            raise ValueError("embedding edits changed; prepare a new import preview")
        return proposal, result

    def import_proposal(
        self, page_id: str, token: str, include_cleanup: bool = False,
        choices: list[Embed3ImportChoice] | None = None,
    ) -> tuple[dict, Embed3ImportResult, list[Embed3FillOp]]:
        from .review import ImportReview

        proposal, result, fills, _states, _masks = ImportReview(self).resolve(
            page_id, token, choices, include_cleanup=include_cleanup, require_ready=True,
        )
        return proposal, result, fills

    def preview_import_choices(
        self, page_id: str, token: str, choices: list[Embed3ImportChoice] | None, show_cleaned: bool,
        remove_raster: bool = False,
    ) -> str:
        from .review import ImportReview

        return ImportReview(self).preview(page_id, token, choices, show_cleaned, remove_raster).url

    def apply_import(
        self, page_id: str, token: str, include_cleanup: bool,
        choices: list[Embed3ImportChoice] | None = None, remove_raster: bool = False,
    ) -> Embed3ImportResult:
        from .review import ImportReview

        proposal, result, fills, _states, _masks = ImportReview(self).resolve(
            page_id, token, choices, remove_raster, include_cleanup, require_ready=True,
        )
        result.document.fills.extend(fills)
        self.validate_selections(result.document)
        target = self.document_path(page_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock_for(target):
            self.load_import_proposal(page_id, token)
            _atomic_write(target, result.document.model_dump_json(
                indent=2, exclude={"rasterVersion": True, "texts": {"__all__": {"needRender"}}},
            ))
        result.document = self.load_document(page_id)
        return result

    def import_texts(self, page_id: str, request: Embed3ImportRequest) -> tuple[list[str], list[str], Embed3PageDoc]:
        result = self.prepare_import(page_id, request)
        if not request.preview:
            result = self.apply_import(page_id, result.token, False)
        return result.created, result.updated, result.document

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

    def raster_edits(self, page_id: str, document: Embed3PageDoc | None = None) -> np.ndarray:
        """Pixels the raster layer currently covers, after replaying erases."""
        document = document or self.load_document(page_id)
        _pixels, painted = raster.replay(
            self.base_image(page_id),
            document.fills,
            opacity=document.rasterOpacity,
            mask_loader=self.load_mask,
            patch_loader=self.load_patch,
        )
        return painted

    def raster_edit_preview(self, page_id: str, size: str) -> tuple[Path, float, int]:
        long_edge = PREVIEW_SIZES.get(size)
        if long_edge is None:
            raise ValueError(f"unknown preview size {size}")
        document = self.load_document(page_id)
        digest = hashlib.sha1(
            (
                f"{RASTER_PREVIEW_VERSION}:{self.source_version(page_id)}:"
                f"{self.fills_signature(document)}:{long_edge}"
            ).encode("utf-8")
        ).hexdigest()[:20]
        target = self.cache_dir / "raster" / f"{_safe_name(page_id)}-{long_edge}-{digest}.png"
        stats_file = target.with_suffix(".json")
        if target.is_file() and stats_file.is_file():
            try:
                stats = json.loads(stats_file.read_text(encoding="utf-8"))
                return target, float(stats["coverage"]), int(stats["pixels"])
            except (OSError, ValueError, KeyError):
                pass
        overlay, coverage, pixels, _width, _height = raster.overlay_from_mask(
            self.raster_edits(page_id, document), long_edge, raster.RASTER_TINT,
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp.png")
        overlay.save(temp, format="PNG")
        temp.replace(target)
        stats_file.write_text(
            json.dumps({"coverage": coverage, "pixels": pixels}), encoding="utf-8",
        )
        return target, coverage, pixels

    def erase_stroke(
        self, page_id: str, points: list[tuple[int, int]], radius: int,
    ) -> Embed3PageDoc:
        """Brush the raster layer back to the source pixels under the stroke."""
        page = self.page(page_id)
        width, height = page.width, page.height
        stroke = np.zeros((height, width), np.uint8)
        clipped = [
            (min(max(0, int(x)), width - 1), min(max(0, int(y)), height - 1))
            for x, y in points
        ]
        if not clipped:
            raise ValueError("erase stroke has no points")
        size = min(400, max(1, int(radius)))
        if len(clipped) > 1:
            cv2.polylines(
                stroke, [np.array(clipped, np.int32)], False, 255, size * 2, cv2.LINE_8,
            )
        # Round caps: a polyline alone leaves square ends and a single point empty.
        for point in {clipped[0], clipped[-1]}:
            cv2.circle(stroke, point, size, 255, -1)
        mask = stroke > 0
        if not mask.any():
            raise ValueError("erase stroke is empty")
        selection = self.save_mask(mask, 0, 0)
        document = self.load_document(page_id)
        document.fills.append(
            Embed3FillOp(id=new_fill_id(), selection=[selection], erase=True),
        )
        return self.save_document(page_id, document)

    def inpaint_fill(
        self, page_id: str, selection: list[Embed3SelectionOp], model: str, *,
        seed: int = 0, prompt: str = "", flat_fill: bool = True,
        upsample_prompt: bool = False, job=None,
    ) -> dict:
        """Fill the selection with a local model and store an immutable patch."""
        if model not in inpaint_registry.MODEL_IDS:
            raise ValueError(f"unknown inpainting model {model!r}")
        if not selection:
            raise ValueError("create a selection before filling")
        page = self.page(page_id)
        document = self.load_document(page_id)
        # Infer against the complete raster layer; opacity is applied at replay time.
        frozen = document.model_copy(deep=True)
        frozen.rasterOpacity = 1
        pixels = self.composite_array(page_id, frozen)
        mask = self.selection_mask(page_id, frozen, selection)
        if not mask.any():
            raise ValueError("the selection is empty")
        rows = np.flatnonzero(mask.any(axis=1))
        cols = np.flatnonzero(mask.any(axis=0))
        x0, y0 = int(cols[0]), int(rows[0])
        x1, y1 = int(cols[-1]) + 1, int(rows[-1]) + 1
        context = inpaint_config.crop_context(model)
        left, top = max(0, x0 - context), max(0, y0 - context)
        right, bottom = min(page.width, x1 + context), min(page.height, y1 + context)
        crop = np.ascontiguousarray(pixels[top:bottom, left:right])
        crop_mask = mask[top:bottom, left:right]
        options = generate.inpaint_options(
            model, seed=seed, prompt=prompt, flat_fill=flat_fill,
            upsample_prompt=upsample_prompt,
        )
        if job is not None:
            job.check_cancelled()
            job.progress(0, 1, f"{model} · {x1 - x0}×{y1 - y0} px")
        with generate.generation_lock:
            if job is not None:
                job.check_cancelled()
            generated = inpaint_registry.remove_mask(
                crop, crop_mask.astype(np.uint8) * 255, model, options,
            )
        if job is not None:
            job.check_cancelled()
        if generated.shape != crop.shape or generated.dtype != np.uint8:
            raise ValueError("inpainting returned invalid patch pixels")
        rgba = np.dstack((
            generated[y0 - top:y1 - top, x0 - left:x1 - left],
            mask[y0:y1, x0:x1].astype(np.uint8) * 255,
        ))
        patch = self.save_patch(rgba, x0, y0, model, seed)
        fill = Embed3FillOp(id=new_fill_id(), selection=list(selection), patch=patch)
        # Reload after inference so edits made while the model ran are kept.
        latest = self.load_document(page_id)
        latest.fills.append(fill)
        self.save_document(page_id, latest)
        return {
            "pageId": page_id, "fill": fill.id,
            "patch": patch.key, "x": x0, "y": y0, "w": patch.w, "h": patch.h,
        }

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
            mask_loader=self.load_mask,
            patch_loader=self.load_patch,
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
                step = raster.op_mask(image, selection[-1], self.load_mask)
                mask = previous_mask.copy()
                if selection[-1].subtract:
                    mask &= ~step
                else:
                    mask |= step
                self._remember_selection(key, signature, keys, mask)
                return mask
        mask = raster.selection_mask(image, selection, self.load_mask)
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
            "unaccepted": sum(self.unaccepted_count(pid) for pid in ids),
        }

    def unaccepted_count(self, page_id: str) -> int:
        """Visible, unaccepted text layers that an export will leave out."""
        path = self.document_path(page_id)
        if not path.is_file():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        return sum(
            1 for layer in data.get("texts", [])
            if layer.get("visible", True) and not layer.get("accepted", False)
            and str(layer.get("text", "")).strip()
        )


def _lock_for(target: Path) -> threading.Lock:
    key = str(target)
    with _write_locks_guard:
        return _write_locks.setdefault(key, threading.Lock())


def _atomic_write(
    target: Path, content: str, *, encoding: str = "utf-8", newline: str | None = None,
) -> None:
    temp_name = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding=encoding,
            newline=newline,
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
