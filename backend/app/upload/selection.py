"""Image selection and thumbnails under ``<workspace>/final/``."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from ..organize import IMAGE_EXTENSIONS, _load_flat, _sort_key, _split_stem

FINAL_DIR = "final"
THUMB_CACHE = Path(".cache") / "upload"
_thumb_lock = threading.BoundedSemaphore(4)


def final_dir(root: Path) -> Path:
    return Path(root).resolve() / FINAL_DIR


def _relative_to_final(relative: str) -> str:
    """Accept both ``compressed`` and ``final/compressed`` for convenience."""
    value = relative.strip().replace("\\", "/").lstrip("/")
    if value == FINAL_DIR:
        return ""
    if value.startswith(FINAL_DIR + "/"):
        return value[len(FINAL_DIR) + 1 :]
    return value


def _resolve_under(base: Path, relative: str) -> Path:
    base = base.resolve()
    candidate = (base / _relative_to_final(relative)).resolve()
    if candidate != base and base not in candidate.parents:
        raise ValueError(f"path escapes {base.name}/")
    return candidate


def resolve_folder(root: Path, relative: str) -> Path:
    base = final_dir(root)
    if not base.is_dir():
        raise ValueError("final/ does not exist in this workspace")
    folder = _resolve_under(base, relative)
    if not folder.is_dir():
        raise ValueError(f"not a folder: {relative}")
    return folder


def _folder_files(folder: Path) -> list[Path]:
    return [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS]


def list_folders(root: Path) -> list[dict]:
    base = final_dir(root)
    if not base.is_dir():
        return []
    found: list[dict] = []
    directories = [base] + sorted(
        (path for path in base.rglob("*") if path.is_dir()),
        key=lambda path: _sort_key(path.relative_to(base).as_posix()),
    )
    for directory in directories:
        files = _folder_files(directory)
        if not files:
            continue
        found.append(
            {
                "path": directory.relative_to(Path(root).resolve()).as_posix(),
                "name": "final" if directory == base else directory.relative_to(base).as_posix(),
                "count": len(files),
                "bytes": sum(path.stat().st_size for path in files),
            }
        )
    return found


def _dimensions(path: Path) -> tuple[int | None, int | None]:
    try:
        with Image.open(path) as image:
            return image.size
    except (OSError, UnidentifiedImageError):
        return None, None


def list_images(root: Path, relative: str, exclude_censored: bool = True) -> dict:
    folder = resolve_folder(root, relative)
    root_path = Path(root).resolve()
    images: list[dict] = []
    excluded = 0
    for path in sorted(_folder_files(folder), key=lambda item: _sort_key(item.name)):
        _, censored = _split_stem(path.stem)
        is_excluded = bool(exclude_censored and censored)
        if is_excluded:
            excluded += 1
        width, height = _dimensions(path)
        stat = path.stat()
        images.append(
            {
                "name": path.name,
                "path": path.relative_to(root_path).as_posix(),
                "bytes": stat.st_size,
                "width": width,
                "height": height,
                "excluded": is_excluded,
                "reason": "censored variant" if is_excluded else None,
                "version": f"{stat.st_mtime_ns}-{stat.st_size}",
            }
        )
    return {
        "folder": relative,
        "images": images,
        "excludedCount": excluded,
        "totalBytes": sum(image["bytes"] for image in images),
    }


def resolve_file(root: Path, relative: str, name: str) -> Path:
    folder = resolve_folder(root, relative)
    if "/" in name or "\\" in name or name in {"", ".", ".."}:
        raise ValueError(f"invalid image name: {name!r}")
    candidate = (folder / name).resolve()
    if candidate.parent != folder:
        raise ValueError(f"invalid image name: {name!r}")
    if not candidate.is_file() or candidate.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"{name} is not an image in {relative}")
    return candidate


def resolve_selection(
    root: Path,
    relative: str,
    names: list[str],
    exclude_censored: bool = True,
) -> list[tuple[str, Path]]:
    folder = resolve_folder(root, relative)
    available = {path.name: path for path in _folder_files(folder)}
    if not names:
        names = sorted(available, key=_sort_key)
    selected: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name in names:
        if name in seen:
            continue
        path = available.get(name)
        if path is None:
            raise ValueError(f"{name} is not an image in {relative}")
        _, censored = _split_stem(path.stem)
        if exclude_censored and censored:
            raise ValueError(f"{name} is a censored variant")
        seen.add(name)
        selected.append((name, path))
    return selected


def thumbnail(root: Path, relative: str, max_side: int = 320) -> bytes:
    root_path = Path(root).resolve()
    path = _resolve_under(final_dir(root_path), relative)
    if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError(f"not an image: {relative}")
    side = max(64, min(1024, int(max_side)))
    stat = path.stat()
    key = hashlib.sha1(
        f"{path}|{stat.st_mtime_ns}|{stat.st_size}|{side}".encode("utf-8")
    ).hexdigest()[:20]
    cache_dir = root_path / THUMB_CACHE
    target = cache_dir / f"{key}.jpg"
    if target.is_file():
        return target.read_bytes()
    with _thumb_lock:
        if target.is_file():
            return target.read_bytes()
        cache_dir.mkdir(parents=True, exist_ok=True)
        image, _, _ = _load_flat(path)
        try:
            image.thumbnail((side, side), Image.Resampling.LANCZOS)
            tmp = target.with_name(target.name + ".tmp")
            try:
                image.save(tmp, format="JPEG", quality=82, optimize=True)
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
        finally:
            image.close()
    return target.read_bytes()
