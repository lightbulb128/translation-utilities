"""Alignment proposals and export for step 2 (rotate / crop)."""

from __future__ import annotations

import json
from pathlib import Path

from . import imaging
from .detect import detect_page
from .geometry import clamp_crop, rotated_size
from .jobs import Job
from .models import Crop, ExportRequest, GenerateRequest, PageTransform
from .workspace import Page, Workspace


def _png_name(name: str) -> str:
    return f"{Path(name).stem}.png"


def _detect_page(workspace: Workspace, page: Page) -> tuple[float, Crop, list[str]]:
    proxy, _ = workspace.gray_preview(page.id, 1600)
    ph, pw = proxy.shape[:2]
    detection = detect_page(proxy)

    sx = page.width / pw
    sy = page.height / ph
    nw, nh = rotated_size(detection.angle, page.width, page.height)
    crop = clamp_crop(
        detection.crop["x"] * sx,
        detection.crop["y"] * sy,
        detection.crop["w"] * sx,
        detection.crop["h"] * sy,
        nw,
        nh,
    )
    warnings = list(detection.warnings)
    if detection.confidence < 0.6:
        warnings.append("low confidence detection")
    return detection.angle, Crop(**crop), warnings


def _common_size(workspace: Workspace, page_ids: list[str]) -> tuple[int, int]:
    crops = [workspace.transform(pid).crop for pid in page_ids]
    return min(c.w for c in crops), min(c.h for c in crops)


def _fit_size(workspace: Workspace, page: Page, angle: float, crop: Crop, size: tuple[int, int]) -> Crop:
    width, height = size
    nw, nh = rotated_size(angle, page.width, page.height)
    center_x = crop.x + crop.w / 2.0
    center_y = crop.y + crop.h / 2.0
    return Crop(**clamp_crop(center_x - width / 2.0, center_y - height / 2.0, width, height, nw, nh))


def _neighbor_size(workspace: Workspace, page_id: str) -> tuple[tuple[int, int], str]:
    """Size another page would use: its saved crop, or its own detection if untouched."""
    transform = workspace.transform(page_id)
    if transform.status != "raw":
        return (transform.crop.w, transform.crop.h), workspace.page(page_id).name
    page = workspace.page(page_id)
    _, crop, _ = _detect_page(workspace, page)
    return (crop.w, crop.h), page.name


def generate(workspace: Workspace, request: GenerateRequest, job: Job) -> dict:
    ids = [page.id for page in workspace.pages] if request.scope == "all" else request.pageIds
    if request.scope == "page" and not ids:
        raise ValueError("pageIds is required when scope is 'page'")
    ids = [pid for pid in ids if pid in workspace.by_id]
    if not ids:
        raise ValueError("no pages selected")

    job.progress(0, len(ids))
    detected: dict[str, tuple[float, Crop, list[str]]] = {}
    for index, page_id in enumerate(ids, start=1):
        page = workspace.page(page_id)
        angle, crop, warnings = _detect_page(workspace, page)
        detected[page_id] = (angle, crop, warnings)
        job.progress(index, len(ids), page_id)

    all_ids = [page.id for page in workspace.pages]
    policy = request.sizePolicy if request.scope == "all" else "individual"
    group: list[str] = []
    if policy == "interior" and len(all_ids) >= 3:
        group = all_ids[1:-1]
    elif policy == "uniform":
        group = all_ids

    size: tuple[int, int] | None = None
    if group:
        share_ids = [pid for pid in group if pid in detected] or group
        size = _common_size(workspace, share_ids)

    if request.scope == "page" and request.sizeMode == "custom" and request.customSize is None:
        raise ValueError("customSize is required for the 'custom' size mode")

    for page_id in ids:
        angle, crop, warnings = detected[page_id]
        page = workspace.page(page_id)
        fitted = crop
        if size is not None and page_id in group:
            fitted = _fit_size(workspace, page, angle, crop, size)
            if (fitted.w, fitted.h) != size:
                warnings.append("crop clamped to the page, size differs")
        if request.scope == "page":
            target: tuple[int, int] | None = None
            if request.sizeMode in ("previous", "next"):
                neighbor = _neighbor_id(all_ids, page_id, -1 if request.sizeMode == "previous" else 1)
                if neighbor is None:
                    warnings.append(f"no {'previous' if request.sizeMode == 'previous' else 'next'} page to match")
                else:
                    target, _ = _neighbor_size(workspace, neighbor)
            elif request.sizeMode == "custom" and request.customSize is not None:
                target = (request.customSize.w, request.customSize.h)
            if target is not None:
                fitted = _fit_size(workspace, page, angle, fitted, target)
                if (fitted.w, fitted.h) != target:
                    warnings.append("crop clamped to the page, size differs")
        status = "generated"
        workspace.set_transform(
            page_id,
            PageTransform(
                angle=angle,
                crop=fitted,
                scaleX=workspace.transform(page_id).scaleX,
                scaleY=workspace.transform(page_id).scaleY,
                status=status,
                warning="; ".join(dict.fromkeys(warnings)) or None,
            ),
        )
    workspace.save()
    job.message = f"generated {len(ids)} page(s)"
    return {"pages": ids}


def _neighbor_id(all_ids: list[str], page_id: str, delta: int) -> str | None:
    try:
        index = all_ids.index(page_id)
    except ValueError:
        return None
    target = index + delta
    return all_ids[target] if 0 <= target < len(all_ids) else None


def export(workspace: Workspace, request: ExportRequest, job: Job) -> dict:
    out_dir = Path(workspace.root) / workspace.settings.outDir
    ids = request.pageIds or [page.id for page in workspace.pages]
    ids = [pid for pid in ids if pid in workspace.by_id]
    if not request.overwrite:
        existing = [
            name
            for name in (_png_name(workspace.page(pid).name) for pid in ids)
            if (out_dir / name).exists()
        ]
        if existing:
            raise FileExistsError(
                f"{len(existing)} file(s) already exist in {out_dir.name}/ "
                f"(e.g. {existing[0]}); confirm overwrite to continue"
            )
    job.progress(0, len(ids))
    manifest: dict[str, object] = {"version": 1, "pages": {}}
    written: list[str] = []
    for index, page_id in enumerate(ids, start=1):
        page = workspace.page(page_id)
        transform = workspace.transform(page_id)
        job.progress(index - 1, len(ids), page.name)
        image = imaging.load(page.path)
        result = imaging.transform(
            image, transform.angle, transform.crop.model_dump(), transform.scaleX, transform.scaleY
        )
        target = out_dir / _png_name(page.name)
        imaging.save_png(target, result, dpi=page.dpi)
        written.append(target.name)
        manifest["pages"][page_id] = {
            "source": page.name,
            "output": target.name,
            "angle": transform.angle,
            "crop": transform.crop.model_dump(),
            "scale": [transform.scaleX, transform.scaleY],
            "size": [int(result.shape[1]), int(result.shape[0])],
            "dpi": page.dpi,
        }
        job.progress(index, len(ids), page.name)
        del image, result

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_align.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    job.message = f"wrote {len(written)} page(s) to {out_dir.name}"
    return {"outDir": str(out_dir), "files": written}
