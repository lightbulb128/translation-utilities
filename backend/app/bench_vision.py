"""Benchmark every config.json LLM profile with the Step 4 vision detection request.

The benchmark mirrors production exactly: the sample image is copied into a temp
workspace, the per-profile JPEG proxy is built, and ``detect_page`` runs with that
profile's configured image settings.

Usage (from backend/):
    ..\\..\\.venv\\Scripts\\python.exe -m app.bench_vision ..\\sample-image.png

Optional:
    --models seed-turbo,qwen            only these profile ids
    --repeat 2                          run each profile twice
    --timeout 90 --attempts 1           bound each request (default 180 s, 1 try)
    --json bench.json                   also write machine-readable results
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .llm import ResponsesProvider, available_models, load_config
from .translate import detect_page
from .translate_store import TranslateStore

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_IMAGE = "sample-image.png"


def _resolve_image(value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    relative_to_cwd = Path.cwd() / path
    if relative_to_cwd.is_file():
        return relative_to_cwd
    return ROOT / path


def _benches(profile: str, image_path: Path, repeat: int, timeout: float, attempts: int) -> list[dict]:
    config = load_config(profile)
    settings = config.image
    rows: list[dict] = []
    for run in range(1, repeat + 1):
        row = {
            "profile": profile,
            "model": config.model,
            "maxSide": settings.max_side,
            "quality": settings.quality,
            "run": run,
        }
        with tempfile.TemporaryDirectory(prefix="bench-vision-") as tmp:
            case = Path(tmp)
            (case / "raw").mkdir()
            suffix = image_path.suffix.lower() or ".png"
            shutil.copyfile(image_path, case / "raw" / f"bench{suffix}")
            store = TranslateStore(case)
            page = store.page("bench")
            preview = store.ensure_detection_preview(page.id, settings.max_side, settings.quality)
            row["jpegKB"] = round(preview.stat().st_size / 1024, 1)
            started = time.perf_counter()
            try:
                provider = ResponsesProvider(config=config, timeout=timeout, attempts=attempts)
                detect_page(store, page, f"bench-{run}", provider)
                document = store.load_document(page.id)
                elapsed = round(time.perf_counter() - started, 2)
                row.update(
                    ok=True,
                    seconds=elapsed,
                    inputTokens=document.inputTokens,
                    outputTokens=document.outputTokens,
                    bubbles=len(document.bubbles),
                    chars=sum(len(bubble.text) for bubble in document.bubbles),
                    tokensPerSecond=round(document.outputTokens / elapsed, 1) if elapsed else 0,
                )
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad profile must not stop the run
                document = store.load_document(page.id)
                elapsed = round(time.perf_counter() - started, 2)
                row.update(
                    ok=False,
                    seconds=elapsed,
                    inputTokens=document.inputTokens,
                    outputTokens=document.outputTokens,
                    bubbles=len(document.bubbles),
                    chars=sum(len(bubble.text) for bubble in document.bubbles),
                    tokensPerSecond=round(document.outputTokens / elapsed, 1) if elapsed else 0,
                    error=f"{type(exc).__name__}: {exc}",
                )
        rows.append(row)
        _print_row(row)
    return rows


def _print_row(row: dict) -> None:
    status = "ok" if row["ok"] else "ERR"
    print(
        f"{row['profile']:<24} {row['model']:<30} "
        f"{row['maxSide']:>4}q{row['quality']:<3} {status:<3} {row['seconds']:>6.1f}s "
        f"{row.get('inputTokens', 0):>6} {row.get('outputTokens', 0):>6} "
        f"{row.get('tokensPerSecond', 0):>6.1f} {row.get('bubbles', 0):>5} "
        f"{row.get('chars', 0):>7} {row['jpegKB']:>7.0f}KB"
        + (f"  {row['error']}" if not row["ok"] else ""),
        flush=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark config.json vision profiles.")
    parser.add_argument("image", nargs="?", default=DEFAULT_IMAGE, help=f"sample page (default: {DEFAULT_IMAGE})")
    parser.add_argument("--models", help="comma-separated profile ids (default: every profile)")
    parser.add_argument("--repeat", type=int, default=1, help="runs per profile (default: 1)")
    parser.add_argument("--timeout", type=float, default=180.0, help="request timeout in seconds (default: 180)")
    parser.add_argument("--attempts", type=int, default=1, help="attempts per request (default: 1)")
    parser.add_argument("--json", dest="json_path", help="write results to this path as JSON")
    args = parser.parse_args(argv)

    image_path = _resolve_image(args.image)
    if not image_path.is_file():
        parser.error(f"image not found: {image_path}")
    try:
        with Image.open(image_path) as image:
            image.load()
    except (UnidentifiedImageError, OSError) as exc:
        parser.error(f"cannot read image {image_path}: {exc}")

    every = [option.id for option in available_models()]
    if args.models:
        selected = [item.strip() for item in args.models.split(",") if item.strip()]
        unknown = [item for item in selected if item not in every]
        if unknown:
            parser.error(f"unknown profile(s): {', '.join(unknown)}")
        profiles = selected
    else:
        profiles = every
    if not profiles:
        parser.error("config.json has no LLM profiles")

    print(
        f"image: {image_path} | profiles: {len(profiles)} | repeat: {max(1, args.repeat)} | "
        f"timeout: {args.timeout:g}s | attempts: {max(1, args.attempts)}",
        flush=True,
    )
    print(
        f"{'profile':<24} {'model':<30} {'cap':>8} {'':<3} {'time':>7} "
        f"{'in':>6} {'out':>6} {'out/s':>6} {'boxes':>5} {'chars':>7} {'jpeg':>9}",
        flush=True,
    )

    rows: list[dict] = []
    for profile in profiles:
        try:
            rows.extend(_benches(profile, image_path, max(1, args.repeat), args.timeout, max(1, args.attempts)))
        except KeyboardInterrupt:
            print("\ninterrupted", flush=True)
            break
        except Exception as exc:  # noqa: BLE001 - invalid profile should be reported, not fatal
            rows.append(
                {
                    "profile": profile,
                    "model": "?",
                    "maxSide": 0,
                    "quality": 0,
                    "run": 1,
                    "jpegKB": 0,
                    "ok": False,
                    "seconds": 0.0,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            _print_row(rows[-1])

    successes = [row for row in rows if row.get("ok")]
    if successes:
        fastest = min(successes, key=lambda row: row["seconds"])
        print(f"\nfastest: {fastest['profile']} ({fastest['seconds']:.1f}s, run {fastest['run']})", flush=True)
        if max(1, args.repeat) > 1:
            print("mean seconds per profile:", flush=True)
            for profile in profiles:
                runs = [row for row in successes if row["profile"] == profile]
                if runs:
                    mean = sum(row["seconds"] for row in runs) / len(runs)
                    print(f"  {profile:<24} {mean:6.1f}s over {len(runs)} run(s)", flush=True)
    else:
        print("\nno successful runs", flush=True)

    if args.json_path:
        target = Path(args.json_path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"wrote {target}", flush=True)

    return 0 if successes else 1


if __name__ == "__main__":
    sys.exit(main())
