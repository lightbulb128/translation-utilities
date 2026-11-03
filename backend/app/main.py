from __future__ import annotations

import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import align
from .jobs import Jobs
from .llm import ResponsesProvider, available_models
from .models import (
    BubbleOCRRequest,
    ExportRequest,
    GenerateRequest,
    LabelPlusExportRequest,
    LLMStatus,
    LLMTestRequest,
    OpenRequest,
    PageTransform,
    Settings,
    TranslateDetectRequest,
    TranslatePageDoc,
    TranslateRequest,
    TranslateWorkContext,
    UpdateTranslateWorkContext,
    UpdatePagesRequest,
)
from . import labelplus
from . import translate as translate_ops
from .translate_store import EmptyRawDirectoryError, TranslateStore
from .workspace import Workspace

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"

app = FastAPI(title="Manga Translation Utilities", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_state: dict[str, object] = {"workspace": None}
_jobs = Jobs(workers=2)
_dialog_lock = threading.Lock()


def workspace() -> Workspace:
    current = _state.get("workspace")
    if not isinstance(current, Workspace):
        raise HTTPException(status_code=409, detail="no workspace is open")
    return current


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
    _state["workspace"] = ws
    _jobs.submit("previews", lambda job: _warm(ws, job))
    return ws.info().model_dump()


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
    try:
        for page_id in request.pageIds:
            store.page(page_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate-detect",
        lambda current: translate_ops.detect_pages(store, request.pageIds, current, provider),
    )
    return job.snapshot()


@app.post("/api/translate/run")
def translate_run(request: TranslateRequest) -> dict:
    store = translate_store()
    try:
        for page_id in request.pageIds:
            store.page(page_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate",
        lambda current: translate_ops.translate_pages(
            store,
            request.pageIds,
            request.contextPages,
            current,
            provider,
        ),
    )
    return job.snapshot()


@app.post("/api/translate/pages/{page_id}/ocr")
def translate_ocr(page_id: str, request: BubbleOCRRequest) -> dict:
    store = translate_store()
    try:
        store.page(page_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="unknown page") from exc
    provider = _llm_provider(request.modelId)
    job = _jobs.submit(
        "translate-ocr",
        lambda current: _run_ocr(store, page_id, request.bubbleId, current, provider),
    )
    return job.snapshot()


def _run_ocr(store, page_id: str, bubble_id: str, job, provider: ResponsesProvider) -> dict:
    job.progress(0, 1, page_id)
    result = translate_ops.ocr_bubble(store, page_id, bubble_id, job.id, provider)
    job.progress(1, 1, page_id)
    job.message = "text region re-read"
    return {**result, "pages": [page_id]}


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
        candidate = (DIST / full_path).resolve()
        if full_path and candidate.is_file() and DIST in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")


def run(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
