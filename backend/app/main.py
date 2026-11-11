from __future__ import annotations

import io
import json
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from . import align
from . import embed_render
from . import organize
from .comfy import ComfyClient, plan_crop
from .embed_config import load_config
from .embed_store import EmptyRawDirectoryError as EmbedEmptyRawError
from .embed_store import EmbedStore, new_layer_id
from .jobs import Jobs
from .llm import ResponsesProvider, available_models
from .models import (
    BubbleOCRRequest,
    EmbedExportRequest,
    EmbedPageDoc,
    EmbedRasterLayer,
    EmbedRemoveRequest,
    ExportRequest,
    GenerateRequest,
    LabelPlusExportRequest,
    LLMStatus,
    LLMTestRequest,
    OpenRequest,
    OrganizeCompressRequest,
    OrganizeGrayApply,
    OrganizeGrayApplyRequest,
    OrganizeGrayScan,
    OrganizeInfo,
    OrganizeMergePlan,
    OrganizeMergeRequest,
    OrganizeRunRequest,
    OrganizeSplitPlan,
    OrganizeSplitRequest,
    PageTransform,
    Settings,
    TranslateDetectRequest,
    TranslateOCRRequest,
    TranslatePageDoc,
    TranslateRequest,
    TranslateWorkContext,
    UpdateTranslateWorkContext,
    UpdatePagesRequest,
)
from . import labelplus
from . import translate as translate_ops
from . import vision as vision_ops
from .vision import VisionUnavailable
from . import upload_api
from .embed3_api import create_router as create_embed3_router
from .patch_api import router as patch_router
from .translate_store import EmptyRawDirectoryError, TranslateStore
from .workspace import Workspace

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"
# Repo-local cache of the app's own state (never inside an opened workspace).
STATE_DIR = ROOT / ".state"
LAST_WORKSPACE = STATE_DIR / "workspace.json"

_state: dict[str, object] = {"workspace": None}


def _remember_workspace(root: Path | None) -> None:
    """Remember (or forget) the open workspace so the next launch restores it."""
    try:
        if root is None:
            LAST_WORKSPACE.unlink(missing_ok=True)
            return
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = LAST_WORKSPACE.with_name("workspace.json.tmp")
        tmp.write_text(json.dumps({"root": str(root)}, indent=2), encoding="utf-8")
        tmp.replace(LAST_WORKSPACE)
    except OSError:
        # A read-only checkout still runs; it just cannot restore on launch.
        pass


def _restore_workspace() -> None:
    """Reopen the remembered workspace, staying closed when it no longer exists."""
    try:
        raw = json.loads(LAST_WORKSPACE.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return
    root = raw.get("root") if isinstance(raw, dict) else None
    if not isinstance(root, str):
        return
    path = Path(root).expanduser()
    if not path.is_dir():
        return
    try:
        _activate(Workspace(path), remember=False)
    except (OSError, ValueError):
        return


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _restore_workspace()
    yield
    try:
        from .upload.browser import browser_manager

        browser_manager.close()
    except Exception:  # noqa: BLE001 - shutdown must not fail
        pass


app = FastAPI(title="Manga Translation Utilities", version="0.1.0", lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    # The Photoshop plugin (and anything else on this machine) talks to the
    # patch routes from a UXP panel, which sends no browser Origin.
    allow_origin_regex=r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|null)$",
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(patch_router)

_jobs = Jobs(workers=2)
_dialog_lock = threading.Lock()


def workspace() -> Workspace:
    current = _state.get("workspace")
    if not isinstance(current, Workspace):
        raise HTTPException(status_code=409, detail="no workspace is open")
    return current


app.include_router(upload_api.create_router(workspace, _jobs))
app.include_router(create_embed3_router(workspace, _jobs))


@app.get("/api/health")
def health() -> dict:
    current = _state.get("workspace")
    return {
        "ok": True,
        "workspace": current.root if isinstance(current, Workspace) else None,
    }


@app.post("/api/dialog/pick-folder")
def pick_folder() -> dict:
    """Open the native Windows folder picker (runs on a worker thread)."""
    with _dialog_lock:
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            root.update()
            selected = filedialog.askdirectory(title="Select workspace folder")
            root.destroy()
        except Exception as exc:  # noqa: BLE001 - UI falls back to a path box
            raise HTTPException(status_code=501, detail=f"folder dialog unavailable: {exc}") from exc
    return {"path": selected or None}


@app.post("/api/workspace/open")
def open_workspace(request: OpenRequest) -> dict:
    path = Path(request.path).expanduser()
    if not path.is_dir():
        raise HTTPException(status_code=400, detail=f"not a directory: {path}")
    ws = Workspace(path)
    _activate(ws)
    return ws.info().model_dump()


def _activate(ws: Workspace, *, remember: bool = True) -> None:
    """Make `ws` the open workspace and start warming its previews."""
    _state["workspace"] = ws
    if remember:
        _remember_workspace(ws.root)
    _jobs.submit("previews", lambda job: _warm(ws, job))


def _warm(ws: Workspace, job) -> dict:
    pages = ws.pages
    job.progress(0, len(pages) * 2, "previews")
    step = 0
    for page in pages:
        for size in ("thumb", "mid"):
            step += 1
            job.progress(step, len(pages) * 2, f"{page.name} ({size})")
            try:
                ws.ensure_preview(page.id, size)
            except (OSError, ValueError):
                continue
    return {"pages": len(pages)}


@app.get("/api/workspace")
def get_workspace() -> dict:
    return workspace().info().model_dump()


@app.post("/api/workspace/close")
def close_workspace() -> dict:
    _state["workspace"] = None
    _remember_workspace(None)
    return {"ok": True}


@app.put("/api/workspace/settings")
def update_settings(settings: Settings) -> dict:
    ws = workspace()
    ws.settings = settings
    ws.save()
    return ws.info().model_dump()


@app.get("/api/pages/{page_id}/preview")
def page_preview(page_id: str, size: str = Query("mid", pattern="^(thumb|mid|hi)$")) -> FileResponse:
    ws = workspace()
    try:
        path = ws.ensure_preview(page_id, size)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000"})


@app.put("/api/pages/{page_id}")
def update_page(page_id: str, transform: PageTransform) -> dict:
    ws = workspace()
    if page_id not in ws.by_id:
        raise HTTPException(status_code=404, detail="unknown page")
    ws.set_transform(page_id, transform)
    ws.save()
    return {"ok": True}


@app.put("/api/pages")
def update_pages(request: UpdatePagesRequest) -> dict:
    ws = workspace()
    for page_id, transform in request.pages.items():
        if page_id in ws.by_id:
            ws.set_transform(page_id, transform)
    ws.save()
    return {"ok": True, "saved": len(request.pages)}


@app.post("/api/align/generate")
def align_generate(request: GenerateRequest) -> dict:
    ws = workspace()
    job = _jobs.submit("generate", lambda j: align.generate(ws, request, j))
    return job.snapshot()


@app.post("/api/align/export")
def align_export(request: ExportRequest) -> dict:
    ws = workspace()
    job = _jobs.submit("export", lambda j: align.export(ws, request, j))
    return job.snapshot()


@app.get("/api/output/status")
def output_status(pageIds: str = "") -> dict:
    ws = workspace()
    out_dir = Path(ws.root) / ws.settings.outDir
    ids = [pid for pid in pageIds.split(",") if pid] or [page.id for page in ws.pages]
    names = [f"{Path(ws.page(pid).name).stem}.png" for pid in ids if pid in ws.by_id]
    existing = [name for name in names if (out_dir / name).exists()]
    return {
        "dir": str(out_dir),
        "total": len(names),
        "existing": len(existing),
        "samples": existing[:3],
    }


def translate_store() -> TranslateStore:
    ws = workspace()
    try:
        return TranslateStore(ws.root)
    except EmptyRawDirectoryError as exc:
        raise HTTPException(status_code=409, detail="") from exc


@app.get("/api/translate/pages")
def translate_pages() -> dict:
    return translate_store().info().model_dump()


@app.get("/api/translate/pages/{page_id}")
def translate_page(page_id: str) -> dict:
    return translate_store().load_document(page_id).model_dump()


@app.put("/api/translate/pages/{page_id}")
def save_translate_page(page_id: str, document: TranslatePageDoc) -> dict:
    store = translate_store()
    try:
        store.save_document(page_id, document)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/api/translate/pages/{page_id}/clear-detection")
def clear_translate_detection(page_id: str) -> dict:
    store = translate_store()
    try:
        return translate_ops.clear_detection(store, page_id).model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/translate/pages/{page_id}/clear-translation")
def clear_translate_translation(page_id: str) -> dict:
    store = translate_store()
    try:
        return translate_ops.clear_translation(store, page_id).model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/translate/pages/{page_id}/clear-ocr")
def clear_translate_ocr(page_id: str) -> dict:
    store = translate_store()
    try:
        return translate_ops.clear_ocr(store, page_id).model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.put("/api/translate/context")
def save_translate_work_context(context: UpdateTranslateWorkContext) -> dict:
    try:
        translate_store().set_work_summary(context.summary)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True}


@app.get("/api/translate/export/status")
def translate_export_status() -> dict:
    store = translate_store()
    target = store.export_path(labelplus.FILENAME)
    return {"path": str(target), "filename": target.name, "exists": target.is_file()}


@app.post("/api/translate/export/labelplus")
def translate_export_labelplus(request: LabelPlusExportRequest) -> dict:
    store = translate_store()
    try:
        return labelplus.export(store, overwrite=request.overwrite)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/llm/status", response_model=LLMStatus)
def llm_status() -> dict:
    try:
        models = available_models()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "configured": bool(models),
        "models": [model.__dict__ for model in models],
        "defaultModelId": models[0].id if models else None,
    }


@app.post("/api/llm/test")
def llm_test(request: LLMTestRequest) -> dict:
    try:
        return translate_ops.test_connection(_llm_provider(request.modelId))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _llm_provider(model_id: str) -> ResponsesProvider:
    try:
        return ResponsesProvider(model_id=model_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/translate/detect")
def translate_detect(request: TranslateDetectRequest) -> dict:
    store = translate_store()
    _require_pages(store, request.pageIds)
    provider = None
    if request.detectorId != vision_ops.LLM_OPTION:
        try:
            vision_ops.get_detector(request.detectorId)
        except VisionUnavailable as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate-detect",
        lambda current: translate_ops.detect_pages(
            store,
            request.pageIds,
            current,
            provider,
            skip_annotated=request.skipAnnotated,
            detector_id=request.detectorId,
        ),
    )
    return job.snapshot()


@app.post("/api/translate/run")
def translate_run(request: TranslateRequest) -> dict:
    store = translate_store()
    _require_pages(store, request.pageIds)
    provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate",
        lambda current: translate_ops.translate_pages(
            store,
            request.pageIds,
            request.contextPages,
            current,
            provider,
            skip_translated=request.skipTranslated,
            missing_only=request.missingOnly,
        ),
    )
    return job.snapshot()


@app.post("/api/translate/ocr")
def translate_ocr_run(request: TranslateOCRRequest) -> dict:
    store = translate_store()
    _require_pages(store, request.pageIds)
    recognizer = None
    provider = None
    if request.ocrModelId != vision_ops.LLM_OPTION:
        try:
            recognizer = vision_ops.get_recognizer(request.ocrModelId)
        except VisionUnavailable as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate-ocr",
        lambda current: translate_ops.ocr_pages(
            store,
            request.pageIds,
            current,
            recognizer,
            provider,
            skip_existing=request.skipExisting,
            ocr_model_id=request.ocrModelId,
        ),
    )
    return job.snapshot()


@app.post("/api/translate/pages/{page_id}/ocr")
def translate_ocr(page_id: str, request: BubbleOCRRequest) -> dict:
    store = translate_store()
    _require_pages(store, [page_id])
    recognizer = None
    provider = None
    if request.ocrModelId != vision_ops.LLM_OPTION:
        try:
            recognizer = vision_ops.get_recognizer(request.ocrModelId)
        except VisionUnavailable as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate-ocr",
        lambda current: _run_ocr(store, page_id, request.bubbleId, current, provider, recognizer),
    )
    return job.snapshot()


def _run_ocr(store, page_id: str, bubble_id: str, job, provider, recognizer=None) -> dict:
    job.progress(0, 1, page_id)
    job.stream = None
    result = translate_ops.ocr_bubble(
        store,
        page_id,
        bubble_id,
        job.id,
        provider,
        on_progress=job.report_stream,
        recognizer=recognizer,
    )
    job.stream = None
    job.progress(1, 1, page_id)
    job.message = "text region re-read"
    return {**result, "pages": [page_id]}


@app.get("/api/vision/status")
def vision_status() -> dict:
    try:
        models = available_models()
    except RuntimeError:
        models = []
    return vision_ops.vision_status(bool(models))


def _require_pages(store, page_ids: list[str]) -> None:
    try:
        for page_id in page_ids:
            store.page(page_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc


@app.get("/api/translate/pages/{page_id}/mask")
def translate_page_mask(
    page_id: str,
    kind: str = Query("text", pattern="^(text|bubble|panel)$"),
) -> FileResponse:
    store = translate_store()
    try:
        path = store.mask_path(page_id, kind)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="mask not found") from None
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=31536000"})


@app.get("/api/translate/pages/{page_id}/image")
def translate_page_image(
    page_id: str,
    size: str = Query("mid", pattern="^(thumb|mid|hi)$"),
) -> FileResponse:
    store = translate_store()
    try:
        path = store.ensure_preview(page_id, size)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000"})


def embed_store() -> EmbedStore:
    try:
        return EmbedStore(workspace().root)
    except EmbedEmptyRawError as exc:
        raise HTTPException(status_code=409, detail="") from exc


def _embed_layer(store: EmbedStore, page_id: str, layer_id: str):
    document = store.load_document(page_id)
    for layer in document.layers:
        if layer.id == layer_id:
            return document, layer
    raise HTTPException(status_code=404, detail="unknown layer")


@app.get("/api/embed/pages")
def embed_pages() -> dict:
    return embed_store().info().model_dump()


@app.get("/api/embed/status")
def embed_status() -> dict:
    config = load_config()
    reachable, workflow_error, message = ComfyClient(config.comfy).probe()
    font_ready = bool(config.text.font and config.text.font.is_file())
    if not font_ready:
        message = f"{message} No CJK font configured; text layers cannot render.".strip()
    return {
        "comfyReachable": reachable,
        "workflow": str(config.comfy.workflow),
        "workflowError": workflow_error,
        "fontReady": font_ready,
        "fontName": config.text.psd_font_name,
        "message": message,
    }


@app.get("/api/embed/pages/{page_id}")
def embed_page(page_id: str) -> dict:
    return embed_store().load_document(page_id).model_dump()


@app.put("/api/embed/pages/{page_id}")
def embed_save_page(page_id: str, document: EmbedPageDoc) -> dict:
    store = embed_store()
    try:
        store.save_document(page_id, document)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return store.load_document(page_id).model_dump()


@app.get("/api/embed/pages/{page_id}/image")
def embed_page_image(
    page_id: str,
    size: str = Query("mid", pattern="^(thumb|mid|hi)$"),
) -> FileResponse:
    store = embed_store()
    try:
        path = store.ensure_preview(page_id, size)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000"})


@app.get("/api/embed/pages/{page_id}/layers/{layer_id}/image")
def embed_layer_image(page_id: str, layer_id: str) -> FileResponse:
    store = embed_store()
    _, layer = _embed_layer(store, page_id, layer_id)
    if layer.kind != "raster":
        raise HTTPException(status_code=404, detail="not a raster layer")
    path = store.raster_path(page_id, layer)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="layer pixels are missing")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=31536000"})


@app.get("/api/embed/pages/{page_id}/layers/{layer_id}/mask")
def embed_layer_mask(page_id: str, layer_id: str) -> FileResponse:
    store = embed_store()
    _, layer = _embed_layer(store, page_id, layer_id)
    if layer.kind != "raster" or not layer.mask:
        raise HTTPException(status_code=404, detail="layer has no mask")
    path = store.layer_path(page_id, layer.mask)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="mask is missing")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=31536000"})


@app.put("/api/embed/pages/{page_id}/layers/{layer_id}/mask")
async def embed_save_mask(page_id: str, layer_id: str, request: Request) -> dict:
    store = embed_store()
    _, layer = _embed_layer(store, page_id, layer_id)
    if layer.kind != "raster":
        raise HTTPException(status_code=400, detail="only raster layers have masks")
    data = await request.body()
    if not data or len(data) > 96 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="mask payload is empty or too large")
    try:
        with Image.open(io.BytesIO(data)) as image:
            size = image.size
    except Exception as exc:  # noqa: BLE001 - any decode failure is a 422
        raise HTTPException(status_code=422, detail=f"cannot decode mask: {exc}") from exc
    try:
        with Image.open(store.raster_path(page_id, layer)) as source:
            natural = source.size
    except OSError as exc:
        raise HTTPException(status_code=404, detail="layer pixels are missing") from exc
    if size != natural:
        raise HTTPException(
            status_code=422,
            detail=f"mask is {size[0]}x{size[1]}, layer pixels are {natural[0]}x{natural[1]}",
        )
    name = store.write_mask(page_id, layer_id, data)
    document = store.load_document(page_id)
    for item in document.layers:
        if item.id == layer_id and item.kind == "raster":
            item.mask = name
    store.save_document(page_id, document)
    return {"ok": True, "mask": name}


@app.get("/api/embed/pages/{page_id}/layers/{layer_id}/text")
def embed_layer_text(page_id: str, layer_id: str) -> Response:
    store = embed_store()
    _, layer = _embed_layer(store, page_id, layer_id)
    if layer.kind != "text":
        raise HTTPException(status_code=404, detail="not a text layer")
    config = load_config()
    try:
        data, _ = embed_render.render_text(layer, config, store.text_cache_dir())
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/embed/pages/{page_id}/sync")
def embed_sync(page_id: str) -> dict:
    store = embed_store()
    config = load_config()
    try:
        created = store.seed_text_layers(page_id, font_size=config.text.default_font_size)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"created": len(created), "layers": [layer.id for layer in created]}


def _run_remove(store: EmbedStore, page_id: str, request: EmbedRemoveRequest, job, config) -> dict:
    page = store.page(page_id)
    client = ComfyClient(config.comfy)
    created: list[EmbedRasterLayer] = []
    with Image.open(page.path) as source:
        image = source.convert("RGB")
        counter = sum(1 for layer in store.load_document(page_id).layers if layer.kind == "raster")
        job.progress(0, len(request.regions), "starting")
        for index, region in enumerate(request.regions, start=1):
            job.check_cancelled()
            plan = plan_crop(
                (region.x, region.y, region.w, region.h),
                page.width,
                page.height,
                config.comfy.padding,
            )
            patch = client.remove_text(
                image,
                plan,
                job_id=f"{job.id}-{index}",
                check_cancel=job.check_cancelled,
                prompt=request.prompt,
            )
            layer_id = new_layer_id("patch")
            buffer = io.BytesIO()
            patch.save(buffer, format="PNG")
            image_name = store.write_patch(page_id, layer_id, buffer.getvalue())
            counter += 1
            created.append(
                EmbedRasterLayer(
                    id=layer_id,
                    name=f"Patch {counter}",
                    x=region.x,
                    y=region.y,
                    w=region.w,
                    h=region.h,
                    image=image_name,
                )
            )
            job.progress(index, len(request.regions), f"region {index}")

    document = store.load_document(page_id)
    document.layers.extend(created)
    document.sourceVersion = store.source_version(page_id)
    store.save_document(page_id, document)
    return {"page": page_id, "layers": [layer.id for layer in created]}


@app.post("/api/embed/pages/{page_id}/remove")
def embed_remove(page_id: str, request: EmbedRemoveRequest) -> dict:
    store = embed_store()
    try:
        store.page(page_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    config = load_config()
    job = _jobs.submit(
        "embed-remove",
        lambda current: _run_remove(store, page_id, request, current, config),
    )
    return job.snapshot()


def _run_export(store: EmbedStore, page_ids: list[str], fmt: str, job, config) -> dict:
    job.progress(0, len(page_ids))
    files: list[str] = []
    for index, page_id in enumerate(page_ids, start=1):
        job.check_cancelled()
        result = embed_render.export_page(store, page_id, config, fmt, overwrite=True)
        files.append(result["filename"])
        job.progress(index, len(page_ids), result["filename"])
    return {"files": files, "dir": str(store.export_dir), "format": fmt}


@app.post("/api/embed/export")
def embed_export(request: EmbedExportRequest) -> dict:
    store = embed_store()
    page_ids = [pid for pid in request.pageIds if pid in store.by_id] or [page.id for page in store.pages]
    suffix = "psd" if request.format == "psd" else "png"
    existing = [store.export_path(pid, suffix).name for pid in page_ids if store.export_path(pid, suffix).exists()]
    if existing and not request.overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"{len(existing)} {suffix.upper()} file(s) already exist in {store.export_dir}",
        )
    config = load_config()
    job = _jobs.submit(
        "embed-export",
        lambda current: _run_export(store, page_ids, request.format, current, config),
    )
    return job.snapshot()


@app.get("/api/embed/export/status")
def embed_export_status(pageIds: str = "", format: str = Query("psd", pattern="^(psd|png)$")) -> dict:
    return embed_render.export_status(embed_store(), [pid for pid in pageIds.split(",") if pid], format)


def _organize_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


@app.get("/api/organize/info", response_model=OrganizeInfo)
def organize_info() -> dict:
    return organize.info(workspace().root)


@app.get("/api/organize/grayscale", response_model=OrganizeGrayScan)
def organize_grayscale(
    ratio: float = Query(0.95, ge=0.0, le=1.0),
    sample: int = Query(1, ge=1, le=16),
) -> dict:
    try:
        return organize.scan_gray(workspace().root, ratio=ratio, sample=sample)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc


@app.post("/api/organize/grayscale/apply", response_model=OrganizeGrayApply)
def organize_grayscale_apply(request: OrganizeGrayApplyRequest) -> dict:
    try:
        return organize.apply_gray(
            workspace().root,
            request.names,
            ratio=request.ratio,
            sample=request.sample,
        )
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc


@app.post("/api/organize/compress")
def organize_compress(request: OrganizeCompressRequest) -> dict:
    root = workspace().root
    try:
        organize.ensure_original(root)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc
    job = _jobs.submit(
        "organize-compress",
        lambda current: organize.compress(
            root, request.quality, request.maxKb, request.overwrite, current
        ),
    )
    return job.snapshot()


@app.get("/api/organize/split", response_model=OrganizeSplitPlan)
def organize_split_plan() -> dict:
    try:
        return organize.split_plan(workspace().root)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc


@app.post("/api/organize/split")
def organize_split(request: OrganizeSplitRequest) -> dict:
    root = workspace().root
    try:
        plan = organize.split_plan(root)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc
    if plan["problems"]:
        raise HTTPException(status_code=409, detail="; ".join(plan["problems"]))
    if plan["existing"] and not request.overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"final/censored/ already contains {plan['existing']} file(s); confirm replace",
        )
    job = _jobs.submit(
        "organize-split", lambda current: organize.split(root, request.overwrite, current)
    )
    return job.snapshot()


@app.get("/api/organize/merge", response_model=OrganizeMergePlan)
def organize_merge_plan(target: int = Query(18, ge=1, le=500)) -> dict:
    try:
        return organize.merge_plan(workspace().root, target)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc


@app.post("/api/organize/merge")
def organize_merge(request: OrganizeMergeRequest) -> dict:
    root = workspace().root
    try:
        plan = organize.merge_plan(root, request.target)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc
    if plan["problems"]:
        raise HTTPException(status_code=409, detail="; ".join(plan["problems"]))
    if not plan["feasible"]:
        raise HTTPException(status_code=409, detail=plan["reason"])
    if plan["existing"] and not request.overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"final/merged/ already contains {plan['existing']} file(s); confirm replace",
        )
    job = _jobs.submit(
        "organize-merge",
        lambda current: organize.merge(
            root,
            request.target,
            request.quality,
            request.maxKb,
            request.overwrite,
            current,
        ),
    )
    return job.snapshot()


@app.post("/api/organize/run")
def organize_run(request: OrganizeRunRequest) -> dict:
    root = workspace().root
    try:
        organize.ensure_original(root)
    except (OSError, ValueError) as exc:
        raise _organize_error(exc) from exc
    job = _jobs.submit(
        "organize-run",
        lambda current: organize.run_all(
            root,
            gray_names=request.grayNames,
            gray_ratio=request.grayRatio,
            gray_sample=request.graySample,
            quality=request.quality,
            max_kb=request.maxKb,
            target=request.target,
            merge_quality=request.mergeQuality,
            merge_max_kb=request.mergeMaxKb,
            overwrite=request.overwrite,
            job=current,
        ),
    )
    return job.snapshot()


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    return job.snapshot()


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: str) -> dict:
    job = _jobs.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="unknown job")
    return job.snapshot()


@app.exception_handler(KeyError)
def key_error_handler(_, exc: KeyError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": f"not found: {exc}"})


if DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str) -> FileResponse:
        # An unknown API route must be a JSON 404, never the SPA shell: the
        # browser would otherwise try to JSON.parse index.html.
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail=f"unknown API route: /{full_path}")
        candidate = (DIST / full_path).resolve()
        if full_path and candidate.is_file() and DIST in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")


def run(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
