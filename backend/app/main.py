from __future__ import annotations

import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import align
from .jobs import Jobs
from .models import (
    ExportRequest,
    GenerateRequest,
    OpenRequest,
    PageTransform,
    Settings,
    UpdatePagesRequest,
)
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


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = _jobs.get(job_id)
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
