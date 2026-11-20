"""Workspace discovery, persisted per-page transforms and preview caching."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image

from . import imaging
from .models import Crop, PageInfo, PageTransform, Settings, WorkspaceInfo

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
PREVIEW_SIZES = {"thumb": 320, "mid": 1600, "hi": 3200}
STATE_VERSION = 1


def natural_key(value: str) -> list[object]:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value) or "page"


def _source_version(path: Path) -> str:
    """Content stamp for preview URLs, matching the preview cache file key."""
    try:
        stat = path.stat()
    except OSError:
        return "0"
    return f"{stat.st_mtime_ns}-{stat.st_size}"


@dataclass
class Page:
    id: str
    name: str
    path: Path
    width: int
    height: int
    mode: str
    dpi: Optional[float]


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.state_path = self.root / "cut" / "project.json"
        if not self.state_path.resolve().is_relative_to(self.root):
            raise ValueError("Align & Crop state must stay inside the workspace")
        self.cache_dir = self.root / ".cache" / "preview"
        self.pages: list[Page] = []
        self.by_id: dict[str, Page] = {}
        self.settings = Settings()
        self._transforms: dict[str, PageTransform] = {}
        self._lock = threading.RLock()
        self._preview_slots = threading.BoundedSemaphore(2)
        self._preview_locks: dict[str, threading.Lock] = {}
        self._load_state()
        self._discover()

    # ---------------------------------------------------------------- state

    def _load_state(self) -> None:
        path = self.state_path if self.state_path.exists() else self.root / "project.json"
        if not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self.settings = Settings.model_validate(raw.get("settings") or {})
        for page_id, value in (raw.get("pages") or {}).items():
            try:
                self._transforms[page_id] = PageTransform.model_validate(value)
            except ValueError:
                continue
        if path != self.state_path:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            path.rename(self.state_path)

    def save(self) -> None:
        with self._lock:
            payload = {
                "version": STATE_VERSION,
                "settings": self.settings.model_dump(),
                "pages": {pid: t.model_dump() for pid, t in self._transforms.items()},
            }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    # ------------------------------------------------------------ discovery

    def _discover(self) -> None:
        scan_dir = self.root / self.settings.scanDir
        if not scan_dir.is_dir():
            scan_dir = self.root
        self.scan_dir = scan_dir
        files = sorted(
            (p for p in scan_dir.iterdir() if p.suffix.lower() in IMAGE_EXTENSIONS),
            key=lambda p: natural_key(p.name),
        )
        pages: list[Page] = []
        seen: set[str] = set()
        for path in files:
            page_id = path.stem
            while page_id in seen:
                page_id = f"{page_id}_"
            seen.add(page_id)
            try:
                width, height, mode, dpi = imaging.probe(path)
            except (OSError, ValueError):
                continue
            pages.append(Page(page_id, path.name, path, width, height, mode, dpi))
        self.pages = pages
        self.by_id = {page.id: page for page in pages}

        for page in pages:
            if page.id not in self._transforms:
                self._transforms[page.id] = PageTransform(
                    angle=0.0,
                    crop=Crop(x=0, y=0, w=page.width, h=page.height),
                    status="raw",
                )

    # --------------------------------------------------------------- access

    def page(self, page_id: str) -> Page:
        if page_id not in self.by_id:
            raise KeyError(page_id)
        return self.by_id[page_id]

    def transform(self, page_id: str) -> PageTransform:
        return self._transforms[page_id]

    def set_transform(self, page_id: str, transform: PageTransform) -> None:
        with self._lock:
            self._transforms[page_id] = transform

    def info(self) -> WorkspaceInfo:
        return WorkspaceInfo(
            root=str(self.root),
            scanDir=str(self.scan_dir),
            outDir=str(self.root / self.settings.outDir),
            settings=self.settings,
            pages=[
                PageInfo(
                    id=page.id,
                    name=page.name,
                    width=page.width,
                    height=page.height,
                    dpi=page.dpi,
                    mode=page.mode,
                    transform=self._transforms[page.id],
                    sourceVersion=_source_version(page.path),
                )
                for page in self.pages
            ],
        )

    # -------------------------------------------------------------- preview

    def preview_path(self, page_id: str, size: str) -> Path:
        page = self.page(page_id)
        long_edge = PREVIEW_SIZES.get(size)
        if long_edge is None:
            raise ValueError(f"unknown preview size {size}")
        stamp = int(page.path.stat().st_mtime)
        return self.cache_dir / f"{_safe_name(page_id)}-{long_edge}-{stamp}.jpg"

    def ensure_preview(self, page_id: str, size: str) -> Path:
        target = self.preview_path(page_id, size)
        if target.is_file():
            return target
        key = target.name
        with self._lock:
            lock = self._preview_locks.setdefault(key, threading.Lock())
        with lock:
            if target.is_file():
                return target
            page = self.page(page_id)
            with self._preview_slots:
                target.parent.mkdir(parents=True, exist_ok=True)
                with Image.open(page.path) as im:
                    if im.mode.startswith("I") or im.mode == "F":
                        import numpy as np

                        data = np.asarray(im).astype(np.float64)
                        peak = float(data.max()) or 1.0
                        scale = 255.0 / (65535.0 if peak > 255 else peak)
                        im = Image.fromarray(np.clip(data * scale, 0, 255).astype(np.uint8), mode="L")
                    im = im.convert("L" if im.mode in ("1", "L", "LA") else "RGB")
                    long_edge = PREVIEW_SIZES[size]
                    factor = max(1, min(im.width, im.height) // long_edge)
                    if factor > 1:
                        im = im.reduce(factor)
                    im.thumbnail((long_edge, long_edge), Image.LANCZOS)
                    tmp = target.with_suffix(".tmp.jpg")
                    im.save(tmp, format="JPEG", quality=88)
                    tmp.replace(target)
        return target

    def warm_previews(self) -> None:
        for page in self.pages:
            for size in ("thumb", "mid"):
                try:
                    self.ensure_preview(page.id, size)
                except (OSError, ValueError):
                    continue

    def gray_preview(self, page_id: str, long_edge: int = 1600):
        """Grayscale numpy array of the page proxy, used for detection."""
        import cv2

        path = self.ensure_preview(page_id, "mid" if long_edge <= 1600 else "hi")
        try:
            return imaging.load(path, cv2.IMREAD_GRAYSCALE), path
        except ValueError as exc:
            raise ValueError(f"cannot read preview for {page_id}") from exc
