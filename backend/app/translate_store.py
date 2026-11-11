"""Raw-page discovery, previews and per-page translation annotations."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from . import imaging
from .models import (
    DETECT_PROMPT_VERSION,
    TRANSLATE_PROMPT_VERSION,
    TranslateMaskAsset,
    TranslatePageDoc,
    TranslatePageInfo,
    TranslateWorkContext,
    TranslateWorkspaceInfo,
)
from .workspace import IMAGE_EXTENSIONS, natural_key

PREVIEW_SIZES = {"thumb": 320, "mid": 1600, "hi": 3200}
MASK_KINDS = ("text", "bubble", "panel")
_write_locks: dict[str, threading.Lock] = {}
_write_locks_guard = threading.Lock()


class EmptyRawDirectoryError(Exception):
    """Raised when the required raw/ input directory has no usable images."""


@dataclass(frozen=True)
class TranslatePage:
    id: str
    name: str
    path: Path
    width: int
    height: int
    mode: str
    dpi: float | None


class TranslateStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.input_dir = self.root / "raw"
        self.output_dir = self.root / "translate"
        self.pages = self._discover()
        self.by_id = {page.id: page for page in self.pages}

    def _discover(self) -> list[TranslatePage]:
        if not self.input_dir.is_dir():
            raise EmptyRawDirectoryError()
        resolved_input = self.input_dir.resolve()
        if not resolved_input.is_relative_to(self.root):
            raise ValueError("raw directory must be inside the workspace")

        pages: list[TranslatePage] = []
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
            pages.append(TranslatePage(page_id, path.name, path, width, height, mode, dpi))

        if not pages:
            raise EmptyRawDirectoryError()
        return pages

    def info(self) -> TranslateWorkspaceInfo:
        items = []
        for page in self.pages:
            document = self.document_path(page.id)
            page_doc = self.load_document(page.id) if document.is_file() else None
            stat = page.path.stat()
            source_version = f"{stat.st_mtime_ns}-{stat.st_size}"
            items.append(
                TranslatePageInfo(
                    id=page.id,
                    name=page.name,
                    width=page.width,
                    height=page.height,
                    dpi=page.dpi,
                    mode=page.mode,
                    sourceVersion=source_version,
                    hasDocument=document.is_file(),
                    bubbleCount=len(page_doc.bubbles) if page_doc else 0,
                    detected=page_doc.detected if page_doc else False,
                    detectionModel=page_doc.detectionModel if page_doc else None,
                    ocrModel=page_doc.ocrModel if page_doc else None,
                    ocrCount=(
                        sum(bool(bubble.text.strip()) for bubble in page_doc.bubbles)
                        if page_doc
                        else 0
                    ),
                    translatedCount=(
                        sum(bool(bubble.translation) for bubble in page_doc.bubbles)
                        if page_doc
                        else 0
                    ),
                    staleSource=bool(page_doc and page_doc.sourceVersion and page_doc.sourceVersion != source_version),
                    staleDetection=bool(
                        page_doc
                        and page_doc.detected
                        and page_doc.detectionPromptVersion is not None
                        and page_doc.detectionPromptVersion != DETECT_PROMPT_VERSION
                    ),
                    staleTranslation=bool(
                        page_doc
                        and page_doc.translationModel
                        and page_doc.translationPromptVersion != TRANSLATE_PROMPT_VERSION
                        and any(bubble.translation for bubble in page_doc.bubbles)
                    ),
                    lastError=page_doc.lastError if page_doc else None,
                )
            )
        return TranslateWorkspaceInfo(
            root=str(self.root),
            inputDir=str(self.input_dir),
            outputDir=str(self.output_dir),
            workContext=self.load_work_context(),
            pages=items,
        )

    def page(self, page_id: str) -> TranslatePage:
        page = self.by_id.get(page_id)
        if page is None:
            raise KeyError(page_id)
        return page

    def document_path(self, page_id: str) -> Path:
        self.page(page_id)
        target = self.output_dir / f"{page_id}.json"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("translate directory must be inside the workspace")
        return target

    def load_document(self, page_id: str) -> TranslatePageDoc:
        page = self.page(page_id)
        path = self.document_path(page_id)
        stat = page.path.stat()
        source_version = f"{stat.st_mtime_ns}-{stat.st_size}"
        if not path.is_file():
            return TranslatePageDoc(
                pageId=page.id,
                sourceFile=page.name,
                sourceVersion=source_version,
            )
        document = TranslatePageDoc.model_validate_json(path.read_text(encoding="utf-8"))
        if not document.sourceVersion:
            document.sourceVersion = source_version
        return document

    @property
    def work_context_path(self) -> Path:
        target = self.output_dir / "_work-context.json"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("translate directory must be inside the workspace")
        return target

    def load_work_context(self) -> TranslateWorkContext:
        path = self.work_context_path
        if not path.is_file():
            return TranslateWorkContext()
        return TranslateWorkContext.model_validate_json(path.read_text(encoding="utf-8"))

    def save_work_context(self, context: TranslateWorkContext) -> None:
        target = self.work_context_path
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            self._atomic_write(target, context.model_dump_json(indent=2))

    def set_work_summary(self, summary: str) -> None:
        target = self.work_context_path
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            context = self.load_work_context()
            context.summary = summary
            self._atomic_write(target, context.model_dump_json(indent=2))

    def add_work_usage(self, input_tokens: int, output_tokens: int) -> None:
        target = self.work_context_path
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            context = self.load_work_context()
            context.inputTokens += input_tokens
            context.outputTokens += output_tokens
            self._atomic_write(target, context.model_dump_json(indent=2))

    def add_page_usage(self, page_id: str, input_tokens: int, output_tokens: int) -> None:
        target = self.document_path(page_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            document = self.load_document(page_id)
            document.inputTokens += input_tokens
            document.outputTokens += output_tokens
            self._atomic_write(target, document.model_dump_json(indent=2))
        self.add_work_usage(input_tokens, output_tokens)

    def save_document(self, page_id: str, document: TranslatePageDoc) -> None:
        page = self.page(page_id)
        if document.pageId != page.id or document.sourceFile != page.name:
            raise ValueError("annotation page and source file must match")
        if not document.sourceVersion:
            document.sourceVersion = self.load_document(page_id).sourceVersion

        bubble_ids: set[str] = set()
        orders: set[int] = set()
        for bubble in document.bubbles:
            if bubble.id in bubble_ids:
                raise ValueError(f"duplicate bubble id: {bubble.id}")
            if bubble.order in orders:
                raise ValueError(f"duplicate bubble order: {bubble.order}")
            if bubble.box.x + bubble.box.w > page.width or bubble.box.y + bubble.box.h > page.height:
                raise ValueError(f"bubble {bubble.id} is outside the source image")
            bubble_ids.add(bubble.id)
            orders.add(bubble.order)

        target = self.document_path(page_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())

        with lock:
            self._atomic_write(target, document.model_dump_json(indent=2))

    def archive_response(self, page_id: str, run_id: str, operation: str, response: dict) -> Path:
        self.page(page_id)
        if operation not in {"detect", "translate", "ocr"}:
            raise ValueError("unknown LLM operation")
        safe_run_id = re.sub(r"[^A-Za-z0-9_-]+", "_", run_id) or "run"
        target = self.root / ".cache" / "llm" / f"{_safe_name(page_id)}-{safe_run_id}-{operation}.json"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("LLM cache must be inside the workspace")
        target.parent.mkdir(parents=True, exist_ok=True)
        with _write_locks_guard:
            lock = _write_locks.setdefault(str(target.resolve()), threading.Lock())
        with lock:
            self._atomic_write(target, json.dumps(response, ensure_ascii=False, indent=2))
        return target

    def mask_dir(self) -> Path:
        target = self.output_dir / "masks"
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("mask directory must be inside the workspace")
        return target

    def mask_path(self, page_id: str, kind: str) -> Path:
        self.page(page_id)
        if kind not in MASK_KINDS:
            raise ValueError(f"unknown mask kind {kind!r}")
        return self.mask_dir() / f"{_safe_name(page_id)}.{kind}.png"

    def write_mask(self, page_id: str, kind: str, mask) -> TranslateMaskAsset:
        """Persist a boolean mask as a 1-bit PNG (white = covered)."""
        target = self.mask_path(page_id, kind)
        return self._write_mask(target, mask)

    def write_instance_mask(self, page_id: str, mask: np.ndarray) -> TranslateMaskAsset:
        self.page(page_id)
        array = np.asarray(mask, dtype=bool)
        digest = hashlib.sha256(str(array.shape).encode() + np.packbits(array).tobytes()).hexdigest()
        target = self.mask_dir() / f"{_safe_name(page_id)}.instance-{digest}.png"
        return self._write_mask(target, array)

    def _write_mask(self, target: Path, mask) -> TranslateMaskAsset:
        target.parent.mkdir(parents=True, exist_ok=True)
        array = np.asarray(mask, dtype=bool)
        image = Image.fromarray((array.astype(np.uint8) * 255), mode="L").convert("1")
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            temp_name = ""
            try:
                with tempfile.NamedTemporaryFile(
                    dir=target.parent,
                    prefix=f".{target.stem}.",
                    suffix=".tmp.png",
                    delete=False,
                ) as temp:
                    temp_name = temp.name
                image.save(temp_name, format="PNG", optimize=True)
                Path(temp_name).replace(target)
            finally:
                if temp_name:
                    Path(temp_name).unlink(missing_ok=True)
        height, width = array.shape
        return TranslateMaskAsset(file=f"masks/{target.name}", width=width, height=height)

    def clear_masks(self, page_id: str) -> None:
        for kind in MASK_KINDS:
            self.mask_path(page_id, kind).unlink(missing_ok=True)
        for path in self.mask_dir().glob(f"{_safe_name(page_id)}.instance-*.png"):
            path.unlink()

    def export_path(self, name: str) -> Path:
        target = self.output_dir / name
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("export file must be inside the workspace")
        return target

    def write_export(
        self,
        target: Path,
        content: str,
        *,
        encoding: str = "utf-8",
        newline: str | None = None,
    ) -> None:
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("export file must be inside the workspace")
        target.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(target.resolve())
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            self._atomic_write(target, content, encoding=encoding, newline=newline)

    def _preview_target(self, page_id: str, tag: str) -> Path:
        page = self.page(page_id)
        stat = page.path.stat()
        return (
            self.root
            / ".cache"
            / "translate"
            / "preview"
            / f"{_safe_name(page_id)}-{tag}-{stat.st_mtime_ns}-{stat.st_size}.jpg"
        )

    def preview_path(self, page_id: str, size: str) -> Path:
        long_edge = PREVIEW_SIZES.get(size)
        if long_edge is None:
            raise ValueError(f"unknown preview size {size}")
        return self._preview_target(page_id, str(long_edge))

    def detection_preview_path(self, page_id: str, max_side: int, quality: int) -> Path:
        return self._preview_target(page_id, f"detect-{max_side}-q{quality}")

    def ensure_preview(self, page_id: str, size: str) -> Path:
        if size not in PREVIEW_SIZES:
            raise ValueError(f"unknown preview size {size}")
        return self._ensure_jpeg(page_id, self.preview_path(page_id, size), PREVIEW_SIZES[size], 88)

    def ensure_detection_preview(self, page_id: str, max_side: int, quality: int) -> Path:
        target = self.detection_preview_path(page_id, max_side, quality)
        return self._ensure_jpeg(page_id, target, max_side, quality)

    def _ensure_jpeg(self, page_id: str, target: Path, long_edge: int, quality: int) -> Path:
        lock_key = str(target)
        with _write_locks_guard:
            lock = _write_locks.setdefault(lock_key, threading.Lock())
        with lock:
            if target.is_file():
                return target
            page = self.page(page_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(page.path) as source:
                image = source.convert("L" if source.mode in ("1", "L", "LA") else "RGB")
                image.thumbnail((long_edge, long_edge), Image.Resampling.LANCZOS)
                temp_name = ""
                try:
                    with tempfile.NamedTemporaryFile(
                        dir=target.parent,
                        prefix=f".{target.stem}.",
                        suffix=".tmp.jpg",
                        delete=False,
                    ) as temp:
                        temp_name = temp.name
                    image.save(temp_name, format="JPEG", quality=quality)
                    Path(temp_name).replace(target)
                finally:
                    if temp_name:
                        Path(temp_name).unlink(missing_ok=True)
        return target

    @staticmethod
    def _atomic_write(
        target: Path,
        content: str,
        *,
        encoding: str = "utf-8",
        newline: str | None = None,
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
        except Exception:
            if temp_name:
                Path(temp_name).unlink(missing_ok=True)
            raise


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value) or "page"
