"""Font inventory for Embed v3.

Every font file under the repository's ``.fonts`` tree is usable. Fonts may sit
in the root or in one of its subfolders, which name the categories the picker
groups them by. Metadata is read with fontTools and cached, because a face can
be 25 MB and the picker asks for all of them at once.

``freetype-py`` cannot open non-ASCII paths on Windows (the bundled fonts have
Chinese names), so each face is copied once into ``.state/cache/embed-v3/fonts`` under
its ASCII id; HarfBuzz reads the original bytes directly.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

import freetype
import uharfbuzz as hb

ROOT = Path(__file__).resolve().parents[3]
FONT_ROOT = ROOT / ".fonts"
CACHE_ROOT = ROOT / ".state" / "cache" / "embed-v3"
CACHE_VERSION = 4
# Faces without usable OS/2 weight data keep their name order after their family's
# weighted faces; nothing is inferred from the name in that case.
WEIGHT_UNKNOWN = 10_000

FONT_SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}
# Features worth surfacing to the operator. ``vert``/``vrt2`` are always applied
# to vertical runs; ``liga``/``dlig`` are the user-facing ligature switch.
INTERESTING_FEATURES = (
    "vert",
    "vrt2",
    "fwid",
    "hwid",
    "dlig",
    "liga",
    "ccmp",
    "palt",
    "vpal",
)
_TIMESTAMP = re.compile(r"\s+\d{6,}$")


def migrate_legacy_cache(root: Path = ROOT) -> None:
    legacy = root / ".cache" / "embed-v3"
    destination = root / ".state" / "cache" / "embed-v3"
    moves: list[tuple[Path, Path]] = []
    emptied: list[Path] = []

    def plan(source: Path, target: Path) -> None:
        if not target.exists():
            moves.append((source, target))
        elif source.is_dir() and target.is_dir():
            for child in source.iterdir():
                plan(child, target / child.name)
            emptied.append(source)
        else:
            raise FileExistsError(f"Cannot migrate repository cache: target already exists: {target}")

    # Only these two directories are global; a workspace opened at the repo root
    # may also have page caches under .cache/embed-v3.
    for name in ("fonts", "samples"):
        source = legacy / name
        if source.exists():
            plan(source, destination / name)
    for source, target in moves:
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)
    for directory in emptied:
        directory.rmdir()
    for directory in (legacy, legacy.parent):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


def font_id_for(relative: str) -> str:
    return "f" + hashlib.sha1(relative.encode("utf-8")).hexdigest()[:10]


def _display_name(stem: str) -> str:
    return _TIMESTAMP.sub("", stem).strip() or stem


@dataclass(frozen=True)
class FontInfo:
    id: str
    name: str
    file: str
    relative: str = ""
    category: str = ""
    family: str = ""
    subfamily: str = ""
    postscript: str = ""
    outlines: str = "ttf"
    features: tuple[str, ...] = ()
    size_mb: float = 0.0
    weight: int = 0
    style: str = ""

    @property
    def family_key(self) -> str:
        """Display name without its trailing style token: 神龙新圆 B-S -> 神龙新圆.

        Only a sort key. It keeps the weight variants of one family together so
        ``weight`` can order them; it is never shown or used to rank a weight.
        """
        if self.style and self.name.endswith(f" {self.style}"):
            return self.name[: -(len(self.style) + 1)]
        return self.name

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "file": self.file,
            "relative": self.relative,
            "category": self.category,
            "family": self.family,
            "subfamily": self.subfamily,
            "postscript": self.postscript,
            "outlines": self.outlines,
            "features": list(self.features),
            "sizeMb": round(self.size_mb, 1),
            "weight": self.weight,
            "style": self.style,
        }


def _sort_key(info: FontInfo) -> tuple:
    """Category, then family, then the face's own OS/2 weight, then name.

    ``usWeightClass`` is only comparable inside one family (神龙明宋 B-S is 550 but
    神龙新圆 B-S is 700), which is why the family is part of the key. Faces with no
    weight data sort after the weighted ones in their family, by name.
    """
    return (
        info.category.casefold(),
        info.family_key.casefold(),
        info.weight if info.weight > 0 else WEIGHT_UNKNOWN,
        info.name.casefold(),
        info.relative,
    )


@dataclass
class FontFace:
    """Shaping + rasterising handles for one face (both carry per-call state)."""

    info: FontInfo
    hb_font: hb.Font = field(repr=False)
    ft_face: freetype.Face = field(repr=False)
    upem: int = 1000
    lock: threading.Lock = field(default_factory=threading.Lock)


def _read_metadata(path: Path) -> dict:
    from fontTools.ttLib import TTFont

    meta = {
        "family": "",
        "subfamily": "",
        "postscript": "",
        "typographic": "",
        "outlines": "cff" if path.suffix.lower() in {".otf", ".otc"} else "ttf",
        "features": [],
        "weight": 0,
    }
    try:
        with TTFont(str(path), lazy=True, fontNumber=0) as font:
            for record in font["name"].names:
                try:
                    if record.nameID == 1 and not meta["family"]:
                        meta["family"] = record.toUnicode()
                    elif record.nameID == 2 and not meta["subfamily"]:
                        meta["subfamily"] = record.toUnicode()
                    elif record.nameID == 6 and not meta["postscript"]:
                        meta["postscript"] = record.toUnicode()
                    elif record.nameID == 17 and not meta["typographic"]:
                        meta["typographic"] = record.toUnicode()
                except Exception:  # noqa: BLE001 - broken name records are common
                    continue
            if "OS/2" in font:
                try:
                    meta["weight"] = int(font["OS/2"].usWeightClass or 0)
                except Exception:  # noqa: BLE001
                    pass
            meta["outlines"] = "ttf" if "glyf" in font else "cff"
            tags: set[str] = set()
            if "GSUB" in font:
                try:
                    for record in font["GSUB"].table.FeatureList.FeatureRecord:
                        tags.add(record.FeatureTag)
                except Exception:  # noqa: BLE001
                    pass
            meta["features"] = [tag for tag in INTERESTING_FEATURES if tag in tags]
    except Exception:  # noqa: BLE001 - one broken font must not hide the rest
        pass
    return meta


def _font_files() -> list[Path]:
    if not FONT_ROOT.is_dir():
        return []
    return sorted(
        path
        for path in FONT_ROOT.rglob("*")
        if path.is_file() and path.suffix.lower() in FONT_SUFFIXES and not path.name.startswith(".")
    )


def category_for(path: Path) -> str:
    """Subfolder name a face lives in; empty when it sits at the .fonts root.

    Only one level of hierarchy is supported, so a nested file is labelled with
    its top-level folder.
    """
    try:
        parts = path.relative_to(FONT_ROOT).parent.parts
    except ValueError:
        return ""
    return parts[0] if parts else ""


def _signature(files: list[Path]) -> str:
    parts: list[str] = []
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        parts.append(f"{path.relative_to(FONT_ROOT).as_posix()}:{stat.st_mtime_ns}:{stat.st_size}")
    return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()


def scan_fonts() -> list[FontInfo]:
    fonts: list[FontInfo] = []
    for path in _font_files():
        relative = path.relative_to(FONT_ROOT).as_posix()
        meta = _read_metadata(path)
        try:
            size_mb = path.stat().st_size / 1_048_576
        except OSError:
            size_mb = 0.0
        fonts.append(
            FontInfo(
                id=font_id_for(relative),
                name=_display_name(path.stem),
                file=str(path),
                relative=relative,
                category=category_for(path),
                family=str(meta["family"]),
                subfamily=str(meta["subfamily"]),
                postscript=str(meta["postscript"]),
                outlines=str(meta["outlines"]),
                features=tuple(str(tag) for tag in meta["features"]),
                size_mb=size_mb,
                weight=int(meta["weight"]),
                style=str(meta["typographic"] or meta["subfamily"]),
            )
        )
    fonts.sort(key=_sort_key)
    return fonts


def _font_from_dict(item: dict) -> FontInfo:
    relative = str(item.get("relative") or "")
    source = item.get("file")
    if not source and relative:
        source = FONT_ROOT / relative
    return FontInfo(
        id=str(item["id"]),
        name=str(item.get("name") or ""),
        file=str(source or ""),
        relative=relative,
        category=str(item.get("category") or ""),
        family=str(item.get("family") or ""),
        subfamily=str(item.get("subfamily") or ""),
        postscript=str(item.get("postscript") or ""),
        outlines=str(item.get("outlines") or "ttf"),
        features=tuple(str(tag) for tag in item.get("features") or ()),
        size_mb=float(item.get("sizeMb") or 0.0),
        weight=int(item.get("weight") or 0),
        style=str(item.get("style") or ""),
    )


def font_stamp(info: FontInfo) -> str:
    try:
        stat = Path(info.file).stat()
    except OSError:
        return "0-0"
    return f"{stat.st_mtime_ns}-{stat.st_size}"


class FontRegistry:
    def __init__(self, cache_dir: Path, *, max_faces: int = 6) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_path = self.cache_dir / "fonts.json"
        self.face_dir = self.cache_dir / "faces"
        self._lock = threading.Lock()
        self._faces: dict[str, FontFace] = {}
        self._max_faces = max(1, max_faces)
        self._fonts: Optional[list[FontInfo]] = None
        self._signature = ""

    def fonts(self, *, refresh: bool = False) -> list[FontInfo]:
        files = _font_files()
        signature = _signature(files)
        with self._lock:
            if self.cache_dir == CACHE_ROOT / "fonts":
                migrate_legacy_cache()
            if self._fonts is not None and not refresh and signature == self._signature:
                return list(self._fonts)
            cached = None if refresh else self._load_cache(signature)
            if cached is None:
                cached = [info.as_dict() for info in scan_fonts()]
                self._write_cache(cached, signature)
            self._fonts = sorted((_font_from_dict(item) for item in cached), key=_sort_key)
            self._signature = signature
            return list(self._fonts)

    def get(self, font_id: str) -> FontInfo:
        for font in self.fonts():
            if font.id == font_id:
                return font
        raise KeyError(font_id)

    def default_font(self) -> Optional[FontInfo]:
        fonts = self.fonts()
        return fonts[0] if fonts else None

    def face(self, font_id: str) -> FontFace:
        with self._lock:
            cached = self._faces.get(font_id)
            if cached is not None:
                return cached
        info = self.get(font_id)
        source = Path(info.file)
        data = source.read_bytes()
        hb_face = hb.Face(data)
        ft_face = freetype.Face(str(self._ascii_copy(info, source)))
        face = FontFace(info=info, hb_font=hb.Font(hb_face), ft_face=ft_face, upem=hb_face.upem)
        with self._lock:
            self._faces[font_id] = face
            while len(self._faces) > self._max_faces:
                oldest = next(iter(self._faces))
                if oldest == font_id:
                    break
                self._faces.pop(oldest, None)
        return face

    def _ascii_copy(self, info: FontInfo, source: Path) -> Path:
        target = self.face_dir / f"{info.id}{source.suffix.lower()}"
        stamp = font_stamp(info)
        marker = target.with_suffix(".stamp")
        if target.is_file() and marker.is_file():
            try:
                if marker.read_text(encoding="utf-8") == stamp:
                    return target
            except OSError:
                pass
        self.face_dir.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp")
        shutil.copyfile(source, temp)
        temp.replace(target)
        marker.write_text(stamp, encoding="utf-8")
        return target

    def _load_cache(self, signature: str) -> Optional[list[dict]]:
        if not self.cache_path.is_file():
            return None
        try:
            parsed = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(parsed, dict):
            return None
        if parsed.get("version") != CACHE_VERSION or parsed.get("signature") != signature:
            return None
        items = parsed.get("fonts")
        if not isinstance(items, list) or not items:
            return None
        for item in items:
            if not isinstance(item, dict) or not Path(str(item.get("file", ""))).is_file():
                return None
        return items

    def _write_cache(self, items: Iterable[dict], signature: str) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        temp = self.cache_path.with_suffix(".tmp")
        temp.write_text(
            json.dumps(
                {"version": CACHE_VERSION, "signature": signature, "fonts": list(items)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        temp.replace(self.cache_path)


registry = FontRegistry(CACHE_ROOT / "fonts")
