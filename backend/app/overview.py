"""Read-only per-phase input summary for the index page."""

from __future__ import annotations

from pathlib import Path

from .organize import list_images
from .workspace import Workspace


def _image_count(directory: Path) -> int:
    return len(list_images(directory))


def _json_count(directory: Path) -> int:
    if not directory.is_dir():
        return 0
    return sum(
        1
        for path in directory.iterdir()
        if path.is_file()
        and path.suffix.lower() == ".json"
        and not path.name.startswith("_")
    )


def _final_folders(root: Path) -> dict[str, int]:
    final = root / "final"
    if not final.is_dir():
        return {}
    counts: dict[str, int] = {}
    for entry in sorted(final.iterdir(), key=lambda path: path.name.lower()):
        if entry.is_dir():
            count = _image_count(entry)
            if count:
                counts[entry.name] = count
    return counts


def _phase(count: int, ready: bool, detail: str) -> dict:
    return {"count": count, "ready": ready, "detail": detail}


def workspace_overview(workspace: Workspace) -> dict:
    root = workspace.root
    scan_label = "scan/" if workspace.scan_dir != root else "the workspace root"
    total = len(workspace.pages)
    processed = sum(
        1 for page in workspace.pages if workspace.transform(page.id).status != "raw"
    )
    raw = _image_count(root / "raw")
    annotated = _json_count(root / "translate")
    documents = _json_count(root / "embed-v3")
    exported = _image_count(root / "embed-v3")
    final = _final_folders(root)
    original = final.get("original", 0)
    compressed = final.get("compressed", 0)
    censored = final.get("censored", 0)
    merged = final.get("merged", 0)
    final_total = sum(final.values())

    align_detail = (
        f"{total} page(s) in {scan_label}"
        + (f" · {processed} processed" if processed else "")
        if total
        else "No scan images in scan/ or the workspace root."
    )
    translate_detail = (
        f"{raw} source image(s) · {annotated} annotated page(s)"
        if raw
        else "No images in raw/ — export Align & Crop pages first."
    )
    embed_detail = (
        f"{raw} source image(s) · {documents} document(s) · {exported} PNG export(s)"
        if raw
        else "No images in raw/."
    )
    organize_detail = (
        (
            f"final/original {original} · compressed {compressed} · "
            f"censored {censored} · merged {merged}"
        )
        if final_total
        else "No images in final/ — add finished pages to final/original/."
    )
    upload_detail = (
        " · ".join(f"{name} {count}" for name, count in final.items())
        if final_total
        else "No images under final/ yet — run Organize first."
    )

    return {
        "root": str(root),
        "phases": {
            "align": _phase(total, total > 0, align_detail),
            "translate": _phase(raw, raw > 0, translate_detail),
            "embed3": _phase(raw, raw > 0, embed_detail),
            "organize": _phase(original, original > 0, organize_detail),
            "upload": _phase(final_total, final_total > 0, upload_detail),
        },
    }
