"""HTTP routes for Embed v3 (manual selection-based lettering)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from PIL import Image

from .embed3 import labelplus as embed3_labelplus
from .embed3 import render as render_page
from .embed3 import text as text_engine
from .embed3.fonts import CACHE_ROOT, font_stamp, registry
from .embed3.store import Embed3Store, EmptyRawDirectoryError, new_fill_id
from .embed3.review import ImportReview
from .inpaint import registry as inpaint_registry
from .jobs import Jobs
from .models import (
    Embed3EraseRequest,
    Embed3ExportRequest,
    Embed3ExportStatus,
    Embed3FillOp,
    Embed3FillRequest,
    Embed3ModelFillRequest,
    Embed3Font,
    Embed3Fonts,
    Embed3ImportRequest,
    Embed3ImportGenerateRequest,
    Embed3ImportApplyRequest,
    Embed3ImportPreviewResult,
    Embed3ImportResult,
    Embed3LabelPlusExport,
    Embed3LabelPlusRequest,
    Embed3LabelPlusStatus,
    Embed3PageDoc,
    Embed3SelectionPreview,
    Embed3SelectionRequest,
    Embed3ServiceStatus,
    Embed3TextLayer,
    Embed3WorkspaceInfo,
)
from .workspace import Workspace

SAMPLE_TEXT = "样例文字"
SAMPLE_VERSION = 1


def _sample_path(font_id: str, text: str, size: int, vertical: bool) -> Path:
    try:
        stamp = font_stamp(registry.get(font_id))
    except KeyError:
        stamp = "0-0"
    digest = hashlib.sha1(
        f"v{SAMPLE_VERSION}\x00{font_id}\x00{stamp}\x00{text}\x00{size}\x00{vertical}".encode("utf-8")
    ).hexdigest()[:16]
    return CACHE_ROOT / "samples" / f"{font_id}-{size}-{'v' if vertical else 'h'}-{digest}.png"


def _write_sample(font_id: str, text: str, size: int, vertical: bool, target: Path) -> None:
    face = registry.face(font_id)
    block = text_engine.render(face, text, size=float(size), vertical=vertical)
    # The render is cropped to ink; keep a small margin so glyph edges never
    # touch the preview border.
    pad = max(4, size // 6)
    padded = Image.new("RGBA", (block.image.width + pad * 2, block.image.height + pad * 2), (0, 0, 0, 0))
    padded.paste(block.image, (pad, pad))
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp.png")
    padded.save(temp, format="PNG")
    temp.replace(target)


def create_router(get_workspace: Callable[[], Workspace], jobs: Jobs) -> APIRouter:
    router = APIRouter(prefix="/api/embed3", tags=["embed3"])

    def store() -> Embed3Store:
        try:
            return Embed3Store(get_workspace().root)
        except EmptyRawDirectoryError as exc:
            raise HTTPException(status_code=409, detail="") from exc

    def unknown_page(page_id: str) -> HTTPException:
        return HTTPException(status_code=404, detail=f"unknown page: {page_id}")

    # ------------------------------------------------------------- status

    @router.get("/status", response_model=Embed3ServiceStatus)
    def status() -> dict:
        fonts = registry.fonts()
        output = ""
        try:
            output = str(store().output_dir)
        except HTTPException:
            pass
        if fonts:
            message = f"{len(fonts)} font(s) available in .fonts/"
        else:
            message = "no fonts found under .fonts/; text cannot be rendered"
        return {
            "fontCount": len(fonts),
            "fontReady": bool(fonts),
            "outputDir": output,
            "message": message,
        }

    @router.get("/fonts", response_model=Embed3Fonts)
    def fonts() -> dict:
        return {
            "fonts": [
                Embed3Font(
                    id=font.id,
                    name=font.name,
                    category=font.category,
                    family=font.family,
                    subfamily=font.subfamily,
                    postscript=font.postscript,
                    features=list(font.features),
                    outlines=font.outlines,
                    sizeMb=round(font.size_mb, 1),
                )
                for font in registry.fonts()
            ]
        }

    @router.get("/fonts/{font_id}/sample")
    def font_sample(
        font_id: str,
        text: str = Query(SAMPLE_TEXT),
        size: int = Query(44, ge=10, le=200),
        vertical: bool = Query(True),
    ) -> FileResponse:
        try:
            registry.get(font_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="unknown font") from exc
        target = _sample_path(font_id, text, size, vertical)
        if not target.is_file():
            _write_sample(font_id, text, size, vertical, target)
        return FileResponse(
            target,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    # -------------------------------------------------------------- pages

    @router.get("/pages", response_model=Embed3WorkspaceInfo)
    def pages() -> dict:
        return store().info().model_dump()

    def load(page_id: str) -> tuple[Embed3Store, Embed3PageDoc]:
        current = store()
        try:
            return current, current.load_document(page_id)
        except KeyError as exc:
            raise unknown_page(page_id) from exc

    @router.get("/pages/{page_id}", response_model=Embed3PageDoc)
    def page(page_id: str) -> dict:
        _current, document = load(page_id)
        return document.model_dump(exclude_none=True)

    @router.put("/pages/{page_id}", response_model=Embed3PageDoc)
    def save_page(page_id: str, document: Embed3PageDoc) -> dict:
        current = store()
        if document.pageId != page_id:
            raise HTTPException(status_code=422, detail="document pageId does not match the path")
        try:
            saved = current.save_document(page_id, document)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return saved.model_dump(exclude_none=True)

    @router.get("/pages/{page_id}/source")
    def source(
        page_id: str,
        size: str = Query("mid", pattern="^(thumb|mid|hi)$"),
    ) -> FileResponse:
        current = store()
        try:
            target = current.ensure_preview(page_id, size, source_only=True)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        return FileResponse(
            target,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=31536000"},
        )

    @router.get("/pages/{page_id}/preview")
    def preview(
        page_id: str,
        size: str = Query("mid", pattern="^(thumb|mid|hi)$"),
    ) -> FileResponse:
        current = store()
        try:
            target = current.ensure_preview(page_id, size)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        return FileResponse(
            target,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=31536000"},
        )

    # ---------------------------------------------------------- selection

    @router.post("/pages/{page_id}/selection", response_model=Embed3SelectionPreview)
    def selection(
        page_id: str,
        request: Embed3SelectionRequest,
        size: str = Query("hi", pattern="^(thumb|mid|hi)$"),
    ) -> dict:
        current = store()
        try:
            target, coverage, pixels = current.selection_preview(page_id, request.selection, size)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        digest = target.stem.rsplit("-", 1)[-1]
        url = f"/api/embed3/pages/{page_id}/selection/{digest}.png?size={size}&v={digest}"
        return {
            "url": url,
            "hash": digest,
            "coverage": coverage,
            "pixels": pixels,
            "width": current.page(page_id).width,
            "height": current.page(page_id).height,
        }

    @router.get("/pages/{page_id}/selection/{digest}.png")
    def selection_image(
        page_id: str,
        digest: str,
        size: str = Query("hi", pattern="^(thumb|mid|hi)$"),
    ) -> FileResponse:
        current = store()
        try:
            target = current.selection_path(page_id, size, digest)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="unknown selection") from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="unknown selection")
        return FileResponse(
            target,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=31536000"},
        )

    @router.post("/pages/{page_id}/fill", response_model=Embed3PageDoc)
    def fill(page_id: str, request: Embed3FillRequest) -> dict:
        current = store()
        _current, document = load(page_id)
        chosen = request.selection if request.selection is not None else document.selection
        if not chosen:
            raise HTTPException(status_code=400, detail="create a selection before filling")
        if str(request.color).strip().lower() != "sample":
            try:
                text_engine.parse_color(str(request.color))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not request.preserveSelection:
            document.selection = list(chosen)
        document.fills.append(
            Embed3FillOp(id=new_fill_id(), color=request.color, selection=list(chosen))
        )
        try:
            return current.save_document(page_id, document).model_dump(exclude_none=True)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/pages/{page_id}/fill-model")
    def fill_model(page_id: str, request: Embed3ModelFillRequest) -> dict:
        current = store()
        _current, document = load(page_id)
        chosen = request.selection if request.selection is not None else document.selection
        if not chosen:
            raise HTTPException(status_code=400, detail="create a selection before filling")
        option = next(
            (item for item in inpaint_registry.model_options() if item.id == request.model), None,
        )
        if option is None or not option.available:
            raise HTTPException(
                status_code=409,
                detail=option.detail if option is not None and option.detail
                else f"{request.model} is not available",
            )
        if not request.preserveSelection:
            document.selection = list(chosen)
            try:
                current.save_document(page_id, document)
            except (OSError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        def work(job) -> dict:
            return current.inpaint_fill(
                page_id, list(chosen), request.model,
                seed=request.seed, prompt=request.prompt,
                flat_fill=request.flatFill, job=job,
                upsample_prompt=request.upsamplePrompt,
            )

        return jobs.submit("embed3-fill", work).snapshot()

    @router.post("/pages/{page_id}/erase", response_model=Embed3PageDoc)
    def erase(page_id: str, request: Embed3EraseRequest) -> dict:
        current = store()
        try:
            document = current.erase_stroke(
                page_id,
                [(point.x, point.y) for point in request.points],
                request.radius,
            )
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return document.model_dump(exclude_none=True)

    @router.get("/pages/{page_id}/raster-overlay")
    def raster_overlay(
        page_id: str, size: str = Query("hi", pattern="^(thumb|mid|hi)$"),
    ) -> FileResponse:
        current = store()
        try:
            target, _coverage, _pixels = current.raster_edit_preview(page_id, size)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return FileResponse(
            target,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=31536000"},
        )

    # --------------------------------------------------------------- text

    @router.post("/pages/{page_id}/texts/{layer_id}/render", response_model=Embed3TextLayer)
    def render_text(page_id: str, layer_id: str) -> dict:
        current = store()
        try:
            document, _layer = current.render_text(page_id, layer_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="unknown text layer") from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        layer = next((item for item in document.texts if item.id == layer_id), None)
        if layer is None:
            raise HTTPException(status_code=404, detail="unknown text layer")
        return layer.model_dump(exclude_none=True)

    @router.get("/pages/{page_id}/texts/{layer_id}.png")
    def text_image(page_id: str, layer_id: str) -> FileResponse:
        current = store()
        try:
            target = current.text_image_path(page_id, layer_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="this text layer is not rendered yet") from exc
        return FileResponse(
            target,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=31536000"},
        )

    @router.post("/pages/{page_id}/import-texts", response_model=Embed3ImportResult)
    def import_texts(page_id: str, request: Embed3ImportRequest) -> dict:
        current = store()
        try:
            registry.get(request.fontId)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail="unknown font") from exc
        try:
            result = current.prepare_import(page_id, request)
            if not request.preview:
                result = current.apply_import(page_id, result.token, False)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return result.model_dump(exclude_none=True)

    @router.post("/pages/{page_id}/import-texts/apply", response_model=Embed3ImportResult)
    def apply_import(page_id: str, request: Embed3ImportApplyRequest) -> dict:
        current = store()
        try:
            return current.apply_import(
                page_id, request.token, request.includeCleanup, request.choices, request.removeRaster,
            ).model_dump(exclude_none=True)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/pages/{page_id}/import-texts/preview", response_model=Embed3ImportPreviewResult)
    def preview_import_choices(page_id: str, request: Embed3ImportApplyRequest) -> dict:
        try:
            result = ImportReview(store()).preview(
                page_id, request.token, request.choices, request.showCleaned, request.removeRaster,
                request.selectedId, request.original, request.cleanupOpacity,
            )
            return result.model_dump()
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/pages/{page_id}/import-texts/generate")
    def generate_import_cleanup(page_id: str, request: Embed3ImportGenerateRequest) -> dict:
        current = store()
        try:
            _proposal, result = current.load_import_proposal(page_id, request.token)
            ImportReview.choices(result, request.choices)
        except KeyError as exc:
            raise unknown_page(page_id) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        job = jobs.submit("embed3-cleanup", lambda job: ImportReview(current).generate(
            page_id, request.token, request.choices, request.removeRaster, job,
        ))
        return job.snapshot()

    @router.get("/import-preview/{key}.jpg")
    def import_preview(key: str) -> FileResponse:
        try:
            target = store().import_asset_path(key, "jpg")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="import preview has expired; prepare it again")
        return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000"})

    # ------------------------------------------------------- labelplus export

    @router.get("/labelplus/status", response_model=Embed3LabelPlusStatus)
    def labelplus_status() -> dict:
        current = store()
        target = current.output_dir / embed3_labelplus.FILENAME
        return {"path": str(target), "filename": target.name, "exists": target.is_file()}

    @router.post("/labelplus", response_model=Embed3LabelPlusExport)
    def labelplus_export(request: Embed3LabelPlusRequest) -> dict:
        try:
            return embed3_labelplus.export(store(), overwrite=request.overwrite)
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # ------------------------------------------------------------- export

    def _ids(store_instance: Embed3Store, requested: list[str]) -> list[str]:
        return [pid for pid in requested if pid in store_instance.by_id] or [
            page.id for page in store_instance.pages
        ]

    @router.get("/export/status", response_model=Embed3ExportStatus)
    def export_status(pageIds: str = "") -> dict:
        current = store()
        return current.export_status([pid for pid in pageIds.split(",") if pid])

    @router.post("/export")
    def export(request: Embed3ExportRequest) -> dict:
        current = store()
        ids = _ids(current, request.pageIds)
        existing = [
            current.export_path(pid).name
            for pid in ids
            if current.export_path(pid).exists()
        ]
        if existing and not request.overwrite:
            raise HTTPException(
                status_code=409,
                detail=f"{len(existing)} PNG file(s) already exist in {current.output_dir}",
            )

        def work(job) -> dict:
            job.progress(0, len(ids), "starting")
            files: list[str] = []
            for index, page_id in enumerate(ids, start=1):
                job.check_cancelled()
                result = render_page.export_page(current, page_id)
                files.append(result["filename"])
                job.progress(index, len(ids), result["filename"])
            return {"files": files, "dir": str(current.output_dir)}

        return jobs.submit("embed3-export", work).snapshot()

    return router
