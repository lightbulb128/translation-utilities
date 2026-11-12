"""Final-output organization: grayscale, compression, censor split and merge.

Everything in this module operates below ``<workspace>/final/``:

* ``original/``     finished translated pages (the only input)
* ``compressed/``   JPEG outputs
* ``censored/``     ``x``/``xc`` pairs resolved in favour of ``xc``
* ``merged/``       page batches sized for an upload target
"""

from __future__ import annotations

import os
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .jobs import Job

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
FINAL_DIR = "final"
ORIGINAL_DIR = "original"
COMPRESSED_DIR = "compressed"
CENSORED_DIR = "censored"
MERGED_DIR = "merged"

DEFAULT_QUALITY = 95
DEFAULT_MAX_KB = 3000
DEFAULT_MERGE_MAX_KB = 10240
DEFAULT_TARGET = 18
GRAY_THRESHOLD = 10
GRAY_RATIO = 0.95
# Longest first: "18censored" must not be treated as "18c" + "ensored".
CENSOR_SUFFIXES = ("censored", "censor", "cen", "c")

_TITLE_RE = re.compile(r"^0*1a?$", re.IGNORECASE)
_SPREAD_RE = re.compile(r"^\d+-\d+a?$", re.IGNORECASE)
_NUMERIC_RE = re.compile(r"^\d+a?$", re.IGNORECASE)
_PAGE_RE = re.compile(r"^(\d+)(?:-(\d+))?")
_CENSOR_BASE_RE = re.compile(r"^\d+(?:-\d+)?a?$", re.IGNORECASE)

_lock = threading.RLock()


def _sort_key(value: str) -> tuple[tuple[int, object], ...]:
    """Natural sort that also tolerates unnumbered names such as ``cover``."""
    parts = re.split(r"(\d+)", value.lower())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts)


def final_dir(root: Path) -> Path:
    return Path(root) / FINAL_DIR


def original_dir(root: Path) -> Path:
    return final_dir(root) / ORIGINAL_DIR


def compressed_dir(root: Path) -> Path:
    return final_dir(root) / COMPRESSED_DIR


def censored_dir(root: Path) -> Path:
    return final_dir(root) / CENSORED_DIR


def merged_dir(root: Path) -> Path:
    return final_dir(root) / MERGED_DIR


def list_images(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    files = [
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    ]
    return sorted(files, key=lambda path: _sort_key(path.name))


def ensure_original(root: Path) -> Path:
    path = original_dir(root)
    if not path.is_dir():
        raise ValueError(f"{FINAL_DIR}/{ORIGINAL_DIR}/ does not exist in this workspace")
    return path


def _count_entries(path: Path) -> int:
    return sum(1 for _ in path.iterdir()) if path.is_dir() else 0


def _prepare_dir(path: Path, overwrite: bool) -> None:
    if path.exists() and not path.is_dir():
        raise ValueError(f"{path} is a file, not a folder")
    if path.is_dir() and any(path.iterdir()):
        if not overwrite:
            raise FileExistsError(f"final/{path.name}/ already contains files; confirm replace")
        for child in list(path.iterdir()):
            if child.is_symlink() or child.is_file():
                child.unlink()
            else:
                shutil.rmtree(child)
    path.mkdir(parents=True, exist_ok=True)


def _dpi(value: object) -> Optional[tuple[float, float]]:
    if isinstance(value, (tuple, list)) and value:
        try:
            x = float(value[0])
            y = float(value[1]) if len(value) > 1 else x
        except (TypeError, ValueError):
            return None
        if x > 0 and y > 0:
            return (x, y)
    if isinstance(value, (int, float)) and value > 0:
        return (float(value), float(value))
    return None


def _flatten(image: Image.Image) -> Image.Image:
    """Return an RGB image with transparency composited onto white."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        try:
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        finally:
            rgba.close()
    if image.mode == "RGB":
        return image
    return image.convert("RGB")


def _load_flat(path: Path) -> tuple[Image.Image, Optional[tuple[float, float]], str]:
    """Load an image upright, flattened to RGB, plus its DPI and source mode."""
    with Image.open(path) as source:
        dpi = _dpi(source.info.get("dpi"))
        mode = source.mode
        image = ImageOps.exif_transpose(source)
        image.load()
        if image is source:
            image = source.copy()
    flat = _flatten(image)
    if flat is not image:
        image.close()
    return flat, dpi, mode


def _gray_ratio(
    image: Image.Image,
    threshold: int = GRAY_THRESHOLD,
    sample: int = 1,
) -> float:
    """Fraction of sampled pixels whose RGB channels are within *threshold* of their mean."""
    sample = max(1, min(16, int(sample)))
    if image.mode != "RGB":
        image = image.convert("RGB")
    width, height = image.size
    # 960 is divisible by both common sample strides (3 and 5), so each block
    # starts on the same sampled grid.
    block = 960
    total = 0
    close_count = 0
    for top in range(0, height, block):
        crop = image.crop((0, top, width, min(top + block, height)))
        try:
            if sample == 1:
                # The dtype change copies, so closing the crop is safe.
                arr = np.asarray(crop, dtype=np.int16)
            else:
                # np.asarray would be a view into the image buffer; copy first.
                arr = np.array(crop)[::sample, ::sample].astype(np.int16, copy=False)
        finally:
            crop.close()
        mean = arr.mean(axis=2, keepdims=True)
        close = np.all(np.abs(arr - mean) <= threshold, axis=2)
        total += int(close.size)
        close_count += int(close.sum())
    return close_count / total if total else 0.0


def scan_gray(
    root: Path,
    ratio: float = GRAY_RATIO,
    sample: int = 1,
) -> dict:
    ratio = max(0.0, min(1.0, float(ratio)))
    sample = max(1, min(16, int(sample)))
    with _lock:
        directory = ensure_original(root)
        files = list_images(directory)
        if not files:
            raise ValueError(f"{FINAL_DIR}/{ORIGINAL_DIR}/ has no supported images")
        candidates: list[dict] = []
        errors: list[str] = []
        for path in files:
            try:
                with Image.open(path) as source:
                    mode = source.mode
                    if mode not in ("RGB", "RGBA"):
                        continue
                    # in_place avoids copying pages that have no EXIF rotation.
                    ImageOps.exif_transpose(source, in_place=True)
                    width, height = source.size
                    image = source
                    flat = _flatten(image)
                    try:
                        gray_ratio = _gray_ratio(flat, GRAY_THRESHOLD, sample)
                    finally:
                        if flat is not image:
                            flat.close()
            except (OSError, ValueError, UnidentifiedImageError) as exc:
                errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
                continue
            if gray_ratio >= ratio:
                candidates.append(
                    {
                        "name": path.name,
                        "mode": mode,
                        "width": width,
                        "height": height,
                        "grayRatio": round(gray_ratio, 4),
                    }
                )
        return {
            "dir": str(directory),
            "total": len(files),
            "ratio": ratio,
            "sample": sample,
            "threshold": GRAY_THRESHOLD,
            "candidates": candidates,
            "errors": errors,
        }


def _safe_child(directory: Path, name: str) -> Optional[Path]:
    base = directory.resolve()
    candidate = (directory / name).resolve()
    if candidate.parent != base:
        return None
    if not candidate.is_file() or candidate.suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    return candidate


def _save_gray_atomic(gray: Image.Image, path: Path, dpi: Optional[tuple[float, float]]) -> None:
    fmt = path.suffix.lstrip(".").upper() or "PNG"
    if fmt == "JPG":
        fmt = "JPEG"
    elif fmt == "TIF":
        fmt = "TIFF"
    kwargs: dict[str, object] = {}
    if dpi:
        kwargs["dpi"] = dpi
    if fmt == "JPEG":
        kwargs.update(quality=95, optimize=True)
    elif fmt == "PNG":
        kwargs.update(optimize=True)
    elif fmt == "WEBP":
        kwargs.update(quality=95)
    tmp = path.with_name(path.name + ".tmp")
    try:
        gray.save(tmp, format=fmt, **kwargs)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def apply_gray(
    root: Path,
    names: list[str],
    ratio: float = GRAY_RATIO,
    sample: int = 1,
    job: Optional[Job] = None,
) -> dict:
    ratio = max(0.0, min(1.0, float(ratio)))
    sample = max(1, min(16, int(sample)))
    with _lock:
        directory = ensure_original(root)
        converted: list[str] = []
        skipped: list[dict] = []
        errors: list[str] = []
        for index, name in enumerate(names, start=1):
            if job is not None:
                job.progress(index - 1, len(names), name)
            path = _safe_child(directory, name)
            if path is None:
                skipped.append({"name": name, "reason": "not an image in final/original"})
                continue
            try:
                image, dpi, mode = _load_flat(path)
                try:
                    if mode not in ("RGB", "RGBA"):
                        skipped.append({"name": name, "reason": f"mode is {mode}, not RGB/RGBA"})
                        continue
                    if _gray_ratio(image, GRAY_THRESHOLD, sample) < ratio:
                        skipped.append(
                            {
                                "name": name,
                                "reason": (
                                    "no longer effectively grayscale "
                                    f"(below ratio {ratio:.2f} at sample {sample})"
                                ),
                            }
                        )
                        continue
                    gray = image.convert("L")
                    try:
                        _save_gray_atomic(gray, path, dpi)
                    finally:
                        gray.close()
                    converted.append(name)
                finally:
                    image.close()
            except (OSError, ValueError, UnidentifiedImageError) as exc:
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
        if job is not None:
            job.progress(len(names), len(names))
            job.message = f"converted {len(converted)} image(s) to grayscale"
        return {"converted": converted, "skipped": skipped, "errors": errors}


def _save_jpeg_capped(
    image: Image.Image,
    target: Path,
    quality: int,
    max_kb: int,
    dpi: Optional[tuple[float, float]],
) -> tuple[int, int, bool]:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    current = max(1, min(100, quality))
    size = 0
    try:
        while True:
            kwargs: dict[str, object] = {
                "format": "JPEG",
                "quality": current,
                "optimize": True,
            }
            if dpi:
                kwargs["dpi"] = dpi
            image.save(tmp, **kwargs)
            size = tmp.stat().st_size
            within = max_kb <= 0 or size <= max_kb * 1024
            if within or current <= 10:
                break
            current = max(10, current - 5)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return current, size, (max_kb <= 0 or size <= max_kb * 1024)


def compress(
    root: Path,
    quality: int = DEFAULT_QUALITY,
    max_kb: int = DEFAULT_MAX_KB,
    overwrite: bool = False,
    job: Optional[Job] = None,
) -> dict:
    with _lock:
        directory = ensure_original(root)
        files = list_images(directory)
        if not files:
            raise ValueError(f"{FINAL_DIR}/{ORIGINAL_DIR}/ has no supported images")

        targets: dict[str, Path] = {}
        for path in files:
            name = f"{path.stem}.jpg"
            key = name.lower()
            if key in targets:
                raise ValueError(f"{targets[key].name} and {path.name} both map to {name}")
            targets[key] = path

        output = compressed_dir(root)
        _prepare_dir(output, overwrite)
        written: list[str] = []
        warnings: list[str] = []
        errors: list[str] = []
        total_bytes = 0
        for index, path in enumerate(files, start=1):
            target = output / f"{path.stem}.jpg"
            try:
                image, dpi, _ = _load_flat(path)
                try:
                    used, size, within = _save_jpeg_capped(image, target, quality, max_kb, dpi)
                finally:
                    image.close()
                written.append(target.name)
                total_bytes += size
                if not within:
                    warnings.append(
                        f"{path.name}: still {size // 1024} KB at quality {used} "
                        f"(max {max_kb} KB)"
                    )
            except (OSError, ValueError, UnidentifiedImageError) as exc:
                errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
            if job is not None:
                job.progress(index, len(files), path.name)

        if not written:
            raise ValueError("no images could be compressed")
        if job is not None:
            job.message = f"wrote {len(written)} JPEG(s) to final/{COMPRESSED_DIR}/"
        return {
            "sourceDir": str(directory),
            "outputDir": str(output),
            "quality": quality,
            "maxKb": max_kb,
            "files": written,
            "warnings": warnings,
            "errors": errors,
            "bytes": total_bytes,
            "message": f"wrote {len(written)} JPEG(s) to final/{COMPRESSED_DIR}/",
        }


# --------------------------------------------------------------------- split


@dataclass(frozen=True)
class PageFile:
    path: Path
    source: str
    logical: str
    censored: bool


def _split_stem(stem: str) -> tuple[str, bool]:
    lowered = stem.lower()
    for suffix in CENSOR_SUFFIXES:
        if lowered.endswith(suffix) and len(stem) > len(suffix):
            base = stem[: -len(suffix)]
            if _CENSOR_BASE_RE.fullmatch(base):
                return base, True
    return stem, False


def _is_title(logical: str) -> bool:
    return bool(_TITLE_RE.fullmatch(logical))


def _is_spread(logical: str) -> bool:
    return bool(_SPREAD_RE.fullmatch(logical))


def _is_numeric(logical: str) -> bool:
    return bool(_NUMERIC_RE.fullmatch(logical))


def _is_fixed(logical: str) -> bool:
    return _is_title(logical) or _is_spread(logical) or not _is_numeric(logical)


def _page_number(logical: str) -> int:
    match = _PAGE_RE.match(logical)
    return int(match.group(1)) if match else 0


def _resolve_pages(directory: Path) -> tuple[list[PageFile], list[dict], list[str], list[str]]:
    """Collapse ``x``/``xc`` groups and return one file per logical page.

    A pair always selects the censored file. A lone censored file keeps its
    logical base so merge can still order it like the page it represents.
    """
    groups: dict[str, list[PageFile]] = {}
    for path in list_images(directory):
        logical, censored = _split_stem(path.stem)
        known = bool(_CENSOR_BASE_RE.fullmatch(logical))
        key = logical if known else path.stem
        page = PageFile(
            path=path,
            source=path.name,
            logical=logical if known else path.stem,
            censored=censored,
        )
        groups.setdefault(key, []).append(page)

    selected: list[PageFile] = []
    pairs: list[dict] = []
    problems: list[str] = []
    warnings: list[str] = []
    for key in sorted(groups, key=_sort_key):
        group = groups[key]
        censored = [page for page in group if page.censored]
        plain = [page for page in group if not page.censored]
        if len(censored) > 1:
            problems.append(
                f"multiple censored variants for {key}: "
                + ", ".join(page.source for page in censored)
            )
            continue
        if censored:
            chosen = censored[0]
            if plain:
                pairs.append(
                    {
                        "base": key,
                        "uncensored": [page.source for page in plain],
                        "censored": chosen.source,
                        "output": f"{key}{chosen.path.suffix.lower()}",
                    }
                )
                if len(plain) > 1:
                    warnings.append(
                        f"{key}: using {chosen.source} and dropping "
                        f"{len(plain)} uncensored variant(s)"
                    )
            selected.append(chosen)
        elif plain:
            if len(plain) > 1:
                problems.append(
                    f"multiple images for {key}: " + ", ".join(page.source for page in plain)
                )
                continue
            selected.append(plain[0])

    selected.sort(key=lambda page: _sort_key(page.logical))
    return selected, pairs, problems, warnings


def _find_collisions(outputs: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    problems: list[str] = []
    for name in outputs:
        key = name.lower()
        if key in seen:
            problems.append(f"output name collision: {seen[key]} and {name}")
        else:
            seen[key] = name
    return problems


def _choose_split_input(root: Path) -> tuple[Path, str]:
    compressed = compressed_dir(root)
    if compressed.is_dir() and list_images(compressed):
        return compressed, COMPRESSED_DIR
    original = original_dir(root)
    if original.is_dir() and list_images(original):
        return original, ORIGINAL_DIR
    raise ValueError(
        f"no images found in final/{COMPRESSED_DIR}/ or final/{ORIGINAL_DIR}/"
    )


def split_plan(root: Path) -> dict:
    with _lock:
        source, kind = _choose_split_input(root)
        selected, pairs, problems, warnings = _resolve_pages(source)
        pair_by_censored = {pair["censored"]: pair for pair in pairs}
        items = []
        for page in selected:
            pair = pair_by_censored.get(page.source)
            items.append(
                {
                    "source": page.source,
                    "output": pair["output"] if pair else page.source,
                    "paired": pair is not None,
                }
            )
        problems = list(problems) + _find_collisions([item["output"] for item in items])
        output = censored_dir(root)
        existing = _count_entries(output)
        can_run = bool(pairs) and not problems
        if problems:
            reason = "Resolve the conflicts first: " + "; ".join(problems[:4])
        elif not pairs:
            reason = (
                f"No <number>/<number>c pairs in {source.name}/; nothing to split."
            )
        else:
            reason = ""
        return {
            "inputDir": str(source),
            "inputKind": kind,
            "outputDir": str(output),
            "total": len(selected),
            "pairs": pairs,
            "items": items,
            "problems": problems,
            "warnings": warnings,
            "existing": existing,
            "canRun": can_run,
            "reason": reason,
        }


def split(root: Path, overwrite: bool = False, job: Optional[Job] = None) -> dict:
    with _lock:
        plan = split_plan(root)
        if plan["problems"]:
            raise ValueError("; ".join(plan["problems"]))
        if not plan["pairs"]:
            if job is not None:
                job.message = plan["reason"]
            return {**plan, "skipped": True, "copied": 0, "message": plan["reason"]}

        output = Path(plan["outputDir"])
        if _count_entries(output) and not overwrite:
            raise FileExistsError(
                f"final/{CENSORED_DIR}/ already contains files; confirm replace"
            )
        _prepare_dir(output, overwrite)
        items = plan["items"]
        for index, item in enumerate(items, start=1):
            shutil.copy2(Path(plan["inputDir"]) / item["source"], output / item["output"])
            if job is not None:
                job.progress(index, len(items), item["output"])
        message = f"wrote {len(items)} image(s) to final/{CENSORED_DIR}/"
        if job is not None:
            job.message = message
        return {
            **plan,
            "skipped": False,
            "copied": len(items),
            "message": message,
        }


# --------------------------------------------------------------------- merge


@dataclass
class MergeRun:
    pages: list[PageFile]
    batches: list[list[PageFile]]


@dataclass
class MergePlan:
    source: Path
    input_kind: str
    target: int
    selected: list[PageFile]
    fixed: list[PageFile]
    runs: list[MergeRun]
    problems: list[str]
    warnings: list[str]
    feasible: bool
    reason: str

    @property
    def batches(self) -> list[list[PageFile]]:
        return [batch for run in self.runs for batch in run.batches]


def _choose_merge_input(root: Path) -> tuple[Path, str]:
    censored = censored_dir(root)
    if censored.is_dir() and list_images(censored):
        # A censored folder left over from an earlier run must not shadow the
        # current input when that input no longer has any x/xc pairs.
        try:
            current = split_plan(root)
        except ValueError:
            current = None
        if current is not None and current["pairs"] and not current["problems"]:
            censored_files = list_images(censored)
            source_by_output = {
                item["output"]: item["source"] for item in current["items"]
            }
            if {path.name for path in censored_files} == set(source_by_output):
                source_dir = Path(current["inputDir"])
                stale = False
                for path in censored_files:
                    source = source_dir / source_by_output[path.name]
                    try:
                        if source.stat().st_mtime > path.stat().st_mtime:
                            stale = True
                            break
                    except OSError:
                        stale = True
                        break
                if not stale:
                    return censored, CENSORED_DIR
    for name in (COMPRESSED_DIR, ORIGINAL_DIR):
        path = final_dir(root) / name
        if path.is_dir() and list_images(path):
            return path, name
    raise ValueError(
        f"no images found in final/{CENSORED_DIR}/, final/{COMPRESSED_DIR}/ "
        f"or final/{ORIGINAL_DIR}/"
    )


def _find_overlaps(selected: list[PageFile]) -> list[str]:
    ranges: list[tuple[int, int, PageFile]] = []
    problems: list[str] = []
    for page in selected:
        match = _PAGE_RE.match(page.logical)
        if not match:
            continue
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start
        if end < start:
            problems.append(f"invalid spread range: {page.source}")
            continue
        ranges.append((start, end, page))
    for left in range(len(ranges)):
        for right in range(left + 1, len(ranges)):
            a_start, a_end, a = ranges[left]
            b_start, b_end, b = ranges[right]
            if a_end < b_start or b_end < a_start:
                continue
            # 01 and 01a are both explicitly kept title pages; 01 and 001 are
            # duplicate titles and should be reported.
            if _is_title(a.logical) and _is_title(b.logical):
                if a.logical.lower().endswith("a") != b.logical.lower().endswith("a"):
                    continue
            problems.append(
                f"{a.source} overlaps {b.source} "
                f"(pages {max(a_start, b_start)}-{min(a_end, b_end)})"
            )
    return problems


def _split_fixed_and_runs(selected: list[PageFile]) -> tuple[list[PageFile], list[list[PageFile]]]:
    fixed: list[PageFile] = []
    runs: list[list[PageFile]] = []
    current: list[PageFile] = []
    last_number: Optional[int] = None
    for page in selected:
        if _is_fixed(page.logical):
            if current:
                runs.append(current)
                current = []
            fixed.append(page)
            last_number = None
            continue
        number = _page_number(page.logical)
        if current and number != last_number + 1:
            runs.append(current)
            current = []
        current.append(page)
        last_number = number
    if current:
        runs.append(current)
    return fixed, runs


def _allocate_batches(runs: list[list[PageFile]], slots: int) -> list[int]:
    counts = [1] * len(runs)
    remaining = slots - len(runs)
    if remaining < 0:
        raise ValueError("not enough output slots for the mergeable runs")
    while remaining > 0:
        candidates = [
            index for index, run in enumerate(runs) if counts[index] < len(run)
        ]
        if not candidates:
            raise ValueError("not enough pages for the requested output count")
        index = max(
            candidates,
            key=lambda item: (len(runs[item]) / counts[item], len(runs[item]), -item),
        )
        counts[index] += 1
        remaining -= 1
    return counts


def _split_batches(run: list[PageFile], count: int) -> list[list[PageFile]]:
    size = len(run) // count
    extra = len(run) % count
    batches: list[list[PageFile]] = []
    start = 0
    for index in range(count):
        # The remainder lands in the last batches so earlier pages merge least.
        take = size + (1 if index >= count - extra else 0)
        batches.append(run[start : start + take])
        start += take
    return batches


def _fixed_output(page: PageFile) -> str:
    return f"{page.logical}.jpg"


def _batch_output(batch: list[PageFile]) -> str:
    first = batch[0].logical
    last = batch[-1].logical
    return f"{first}.jpg" if first == last else f"{first}-{last}.jpg"


def _build_merge_plan(root: Path, target: int) -> MergePlan:
    source, kind = _choose_merge_input(root)
    selected, pairs, problems, warnings = _resolve_pages(source)
    problems = list(problems) + _find_overlaps(selected)
    fixed, runs = _split_fixed_and_runs(selected)
    total = len(selected)
    fixed_count = len(fixed)
    single_count = sum(len(run) for run in runs)
    # Keep the runs visible in the serialized plan even when the target is
    # infeasible; only their batches are empty.
    run_plans = [MergeRun(pages=run, batches=[]) for run in runs]
    feasible = False
    reason = ""

    if problems:
        reason = "Resolve the conflicts first: " + "; ".join(problems[:4])
    elif total <= target:
        reason = (
            f"No merge needed: {total} image(s) already fit within target {target}."
        )
    elif fixed_count + len(runs) > target:
        reason = (
            f"Cannot fit: {fixed_count} kept page(s) and {len(runs)} mergeable run(s) "
            f"need at least {fixed_count + len(runs)} outputs, but target is {target}."
        )
    else:
        slots = target - fixed_count
        counts = _allocate_batches(runs, slots)
        for run_plan, count in zip(run_plans, counts):
            run_plan.batches = _split_batches(run_plan.pages, count)
        feasible = True

    outputs = [_fixed_output(page) for page in fixed]
    outputs += [_batch_output(batch) for run in run_plans for batch in run.batches]
    outputs_problems = _find_collisions(outputs)
    if outputs_problems:
        problems = problems + outputs_problems
        feasible = False
        reason = "Resolve the conflicts first: " + "; ".join(problems[:4])

    return MergePlan(
        source=source,
        input_kind=kind,
        target=target,
        selected=selected,
        fixed=fixed,
        runs=run_plans,
        problems=problems,
        warnings=warnings,
        feasible=feasible,
        reason=reason,
    )


def _serialize_merge_plan(root: Path, plan: MergePlan) -> dict:
    fixed = [
        {"source": page.source, "logical": page.logical, "output": _fixed_output(page)}
        for page in plan.fixed
    ]
    runs = [
        {
            "pages": [page.logical for page in run.pages],
            "batches": [
                {
                    "pages": [page.logical for page in batch],
                    "sources": [page.source for page in batch],
                    "output": _batch_output(batch),
                }
                for batch in run.batches
            ],
        }
        for run in plan.runs
    ]
    batches = plan.batches
    outputs = [item["output"] for item in fixed]
    outputs += [_batch_output(batch) for batch in batches]
    output = merged_dir(root)
    return {
        "inputDir": str(plan.source),
        "inputKind": plan.input_kind,
        "outputDir": str(output),
        "target": plan.target,
        "total": len(plan.selected),
        "fixed": fixed,
        "runs": runs,
        "outputs": outputs,
        "warnings": plan.warnings,
        "problems": plan.problems,
        "feasible": plan.feasible,
        "reason": plan.reason,
        "fixedCount": len(plan.fixed),
        "singleCount": sum(len(run.pages) for run in plan.runs),
        "batchCount": len(batches),
        "outputCount": len(outputs),
        "existing": _count_entries(output),
    }


def merge_plan(root: Path, target: int = DEFAULT_TARGET) -> dict:
    with _lock:
        return _serialize_merge_plan(root, _build_merge_plan(root, target))


def _merge_batch(
    paths: list[Path],
    target: Path,
    quality: int,
    max_kb: int,
) -> tuple[int, int, bool]:
    images: list[Image.Image] = []
    dpi: Optional[tuple[float, float]] = None
    try:
        for path in paths:
            image, image_dpi, _ = _load_flat(path)
            images.append(image)
            if dpi is None:
                dpi = image_dpi
        if not images:
            raise ValueError("cannot merge an empty batch")
        width = max(image.width for image in images)
        height = sum(image.height for image in images)
        canvas = Image.new("RGB", (width, height), (255, 255, 255))
        try:
            y = 0
            for image in images:
                canvas.paste(image, ((width - image.width) // 2, y))
                y += image.height
            return _save_jpeg_capped(canvas, target, quality, max_kb, dpi)
        finally:
            canvas.close()
    finally:
        for image in images:
            image.close()


def merge(
    root: Path,
    target: int = DEFAULT_TARGET,
    quality: int = DEFAULT_QUALITY,
    max_kb: int = DEFAULT_MERGE_MAX_KB,
    overwrite: bool = False,
    job: Optional[Job] = None,
) -> dict:
    with _lock:
        plan = _build_merge_plan(root, target)
        if plan.problems:
            raise ValueError("; ".join(plan.problems))
        if not plan.feasible:
            raise ValueError(plan.reason)

        output = merged_dir(root)
        if _count_entries(output) and not overwrite:
            raise FileExistsError("final/merged/ already contains files; confirm replace")
        _prepare_dir(output, overwrite)

        outputs: list[str] = []
        warnings = list(plan.warnings)
        total = len(plan.fixed) + len(plan.batches)
        done = 0

        for page in plan.fixed:
            name = _fixed_output(page)
            image, dpi, _ = _load_flat(page.path)
            try:
                used, size, within = _save_jpeg_capped(
                    image, output / name, quality, max_kb, dpi
                )
            finally:
                image.close()
            outputs.append(name)
            if not within:
                warnings.append(
                    f"{name}: still {size // 1024} KB at quality {used} "
                    f"(max {max_kb} KB)"
                )
            done += 1
            if job is not None:
                job.progress(done, total, page.source)

        for batch in plan.batches:
            name = _batch_output(batch)
            used, size, within = _merge_batch(
                [page.path for page in batch], output / name, quality, max_kb
            )
            outputs.append(name)
            if not within:
                warnings.append(
                    f"{name}: still {size // 1024} KB at quality {used} "
                    f"(max {max_kb} KB)"
                )
            done += 1
            if job is not None:
                job.progress(done, total, name)

        message = f"wrote {len(outputs)} image(s) to final/{MERGED_DIR}/"
        if job is not None:
            job.message = message
        return {
            "inputDir": str(plan.source),
            "inputKind": plan.input_kind,
            "outputDir": str(output),
            "target": target,
            "quality": quality,
            "maxKb": max_kb,
            "outputs": outputs,
            "fixed": [page.source for page in plan.fixed],
            "batchCount": len(plan.batches),
            "warnings": warnings,
            "message": f"wrote {len(outputs)} image(s) to final/{MERGED_DIR}/",
        }


# ------------------------------------------------------------------- run all


def run_all(
    root: Path,
    *,
    gray_names: list[str],
    gray_ratio: float = GRAY_RATIO,
    gray_sample: int = 1,
    quality: int = DEFAULT_QUALITY,
    max_kb: int = DEFAULT_MAX_KB,
    target: int = DEFAULT_TARGET,
    merge_quality: int = DEFAULT_QUALITY,
    merge_max_kb: int = DEFAULT_MERGE_MAX_KB,
    overwrite: bool = False,
    job: Optional[Job] = None,
) -> dict:
    with _lock:
        directory = ensure_original(root)
        if not list_images(directory):
            raise ValueError(f"{FINAL_DIR}/{ORIGINAL_DIR}/ has no supported images")
        if not overwrite:
            for path in (compressed_dir(root), merged_dir(root)):
                if _count_entries(path):
                    raise FileExistsError(
                        f"final/{path.name}/ already contains files; confirm replace"
                    )

        result: dict = {}

        if job is not None:
            job.progress(0, 4, "grayscale")
        if gray_names:
            result["gray"] = apply_gray(
                root, gray_names, gray_ratio, gray_sample, job
            )
        else:
            result["gray"] = {"skipped": True, "reason": "no grayscale candidates selected"}

        if job is not None:
            job.progress(1, 4, "compress")
        result["compress"] = compress(root, quality, max_kb, overwrite, job)

        if job is not None:
            job.progress(2, 4, "split")
        try:
            split_result = split(root, overwrite, job)
        except (ValueError, FileExistsError) as exc:
            split_result = {"skipped": True, "reason": str(exc)}
        if overwrite and split_result.get("skipped"):
            try:
                current_split = split_plan(root)
            except ValueError:
                current_split = None
            if (
                current_split is not None
                and not current_split["pairs"]
                and not current_split["problems"]
            ):
                # The current input has no x/xc pairs, so an older censored
                # folder must not leak into the merge step.
                _prepare_dir(censored_dir(root), overwrite=True)
                split_result["cleared"] = True
        result["split"] = split_result

        if job is not None:
            job.progress(3, 4, "merge")
        try:
            result["merge"] = merge(
                root, target, merge_quality, merge_max_kb, overwrite, job
            )
        except (ValueError, FileExistsError) as exc:
            result["merge"] = {"skipped": True, "reason": str(exc)}

        if job is not None:
            job.progress(4, 4, "done")

        parts: list[str] = []
        compressed = result["compress"].get("files") or []
        if compressed:
            parts.append(f"{len(compressed)} compressed")
        if not result["split"].get("skipped"):
            parts.append(f"{result['split'].get('copied', 0)} split")
        if not result["merge"].get("skipped"):
            parts.append(f"{len(result['merge'].get('outputs') or [])} merged")
        message = "Organize complete: " + ", ".join(parts) if parts else "Organize complete"
        skipped = []
        if result["split"].get("skipped"):
            skipped.append("split skipped")
        if result["merge"].get("skipped"):
            skipped.append("merge skipped")
        if skipped:
            message += f" ({', '.join(skipped)})"
        result["message"] = message
        if job is not None:
            job.message = message
        return result


# ---------------------------------------------------------------------- info


def _folder_info(path: Path) -> dict:
    return {
        "path": str(path),
        "exists": path.is_dir(),
        "count": len(list_images(path)),
    }


def info(root: Path) -> dict:
    base = final_dir(root)
    return {
        "root": str(Path(root)),
        "finalDir": str(base),
        "original": _folder_info(base / ORIGINAL_DIR),
        "compressed": _folder_info(base / COMPRESSED_DIR),
        "censored": _folder_info(base / CENSORED_DIR),
        "merged": _folder_info(base / MERGED_DIR),
    }
