"""HTTP face of the text-removal black box, for the Photoshop plugin.

The UXP plugin in ``ps-plugin/`` cannot plan Kontext crops or convert ComfyUI
graphs, so it asks this router for both halves of one job: first the padded crop
rectangle (``/plan``), then the pixels for it (``/remove``). Requests carry raw
pixels and no workspace, so the plugin works on any open document without a
gallery folder.

Run the sidecar on its own with ``python -m app.patch_api`` (127.0.0.1:8010);
the full app in ``main.py`` mounts the same router on its own port.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import io
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from PIL import Image

from .comfy import ComfyClient, ComfyError, CropPlan, load_workflow, plan_crop, workflow_prompt
from .embed_config import load_config

# Guardrails for what a single plugin request may push through the model.
MAX_CROP_SIDE = 8192
MAX_CROP_PIXELS = 24_000_000

router = APIRouter(prefix="/api/patch", tags=["patch"])


class PatchBox(BaseModel):
    x: int
    y: int
    w: int = Field(gt=0)
    h: int = Field(gt=0)


class PatchPlanRequest(BaseModel):
    box: PatchBox
    pageWidth: int = Field(gt=0)
    pageHeight: int = Field(gt=0)
    padding: float | None = Field(default=None, ge=0.0, le=0.5)


class PatchRemoveRequest(BaseModel):
    cropWidth: int = Field(gt=0, le=MAX_CROP_SIDE)
    cropHeight: int = Field(gt=0, le=MAX_CROP_SIDE)
    inner: PatchBox
    channels: int = Field(default=3, ge=1, le=3)
    image: str
    prompt: str | None = None


class PatchResult(BaseModel):
    patch: str
    width: int
    height: int
    channels: int
    seconds: float
    prompt: str


class PatchMark(BaseModel):
    step: str


# The UXP sandbox cannot write a log the developer can read after Photoshop dies,
# so the panel posts its progress here before each native call.
TRACE_PATH = Path(tempfile.gettempdir()) / "comfy-patch-trace.log"


@router.post("/mark")
def patch_mark(mark: PatchMark) -> dict:
    try:
        with TRACE_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%H:%M:%S')}  {mark.step[:400]}\n")
    except OSError:
        pass
    return {"ok": True}


@router.get("/health")
def patch_health() -> dict:
    """ComfyUI reachability plus the defaults the plugin dialog pre-fills."""
    config = load_config()
    reachable, workflow_error, message = ComfyClient(config.comfy).probe()
    workflow_default = ""
    try:
        workflow_default = workflow_prompt(load_workflow(config.comfy.workflow))
    except ComfyError:
        pass
    return {
        "ok": reachable and workflow_error is None,
        "comfyUrl": config.comfy.url,
        "comfyReachable": reachable,
        "workflowError": workflow_error,
        "message": message,
        "padding": config.comfy.padding,
        "prompt": config.comfy.prompt or workflow_default,
        "timeout": config.comfy.timeout,
        "maxSide": MAX_CROP_SIDE,
    }


@router.post("/plan")
def patch_plan(request: PatchPlanRequest) -> dict:
    """Where the plugin should read pixels for a selection, and where the box sits.

    Padding and the Kontext bucket aspect are applied here so the plugin never
    has to know about the model's input geometry.
    """
    config = load_config()
    padding = config.comfy.padding if request.padding is None else request.padding
    box = request.box
    if box.x < 0 or box.y < 0 or box.x + box.w > request.pageWidth or box.y + box.h > request.pageHeight:
        raise HTTPException(status_code=422, detail="selection lies outside the page")
    plan = plan_crop((box.x, box.y, box.w, box.h), request.pageWidth, request.pageHeight, padding)
    if plan.w > MAX_CROP_SIDE or plan.h > MAX_CROP_SIDE or plan.w * plan.h > MAX_CROP_PIXELS:
        raise HTTPException(
            status_code=422,
            detail=f"selection is too large to send ({plan.w}x{plan.h}); select a smaller region",
        )
    return {
        "crop": {"x": plan.x, "y": plan.y, "w": plan.w, "h": plan.h},
        "inner": {
            "x": plan.x + plan.inner_x,
            "y": plan.y + plan.inner_y,
            "w": plan.inner_w,
            "h": plan.inner_h,
        },
        "padding": padding,
    }


@router.post("/remove")
def patch_remove(request: PatchRemoveRequest) -> PatchResult:
    """Run the removal workflow on raw crop pixels and return raw patch pixels."""
    config = load_config()
    if request.channels not in (1, 3):
        raise HTTPException(status_code=422, detail="channels must be 1 (grayscale) or 3 (RGB)")
    inner = request.inner
    if inner.x < 0 or inner.y < 0 or inner.x + inner.w > request.cropWidth or inner.y + inner.h > request.cropHeight:
        raise HTTPException(status_code=422, detail="inner box lies outside the crop")
    try:
        data = base64.b64decode(request.image, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"cannot decode pixels: {exc}") from exc
    expected = request.cropWidth * request.cropHeight * request.channels
    if len(data) != expected:
        raise HTTPException(
            status_code=422,
            detail=f"expected {expected} pixel bytes for {request.cropWidth}x{request.cropHeight}, got {len(data)}",
        )

    mode = "L" if request.channels == 1 else "RGB"
    image = Image.frombytes(mode, (request.cropWidth, request.cropHeight), data)
    plan = CropPlan(
        x=0,
        y=0,
        w=request.cropWidth,
        h=request.cropHeight,
        inner_x=inner.x,
        inner_y=inner.y,
        inner_w=inner.w,
        inner_h=inner.h,
    )
    prompt = (request.prompt or "").strip() or config.comfy.prompt.strip() or None

    started = time.perf_counter()
    try:
        patch = ComfyClient(config.comfy).remove_text(
            image,
            plan,
            job_id=f"ps-{uuid.uuid4().hex[:12]}",
            prompt=prompt,
        )
    except ComfyError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    seconds = time.perf_counter() - started

    if request.channels == 1:
        patch = patch.convert("L")
    else:
        patch = patch.convert("RGB")
    buffer = io.BytesIO()
    patch.save(buffer, format="PNG")
    return PatchResult(
        patch=base64.b64encode(patch.tobytes()).decode("ascii"),
        width=patch.width,
        height=patch.height,
        channels=len(patch.getbands()),
        seconds=round(seconds, 2),
        prompt=prompt or "",
    )


def create_app():
    """The plugin-only sidecar: this router and nothing else."""
    from fastapi import FastAPI

    sidecar = FastAPI(title="ComfyUI text removal for Photoshop", version="0.1.0")
    sidecar.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    sidecar.include_router(router)
    return sidecar


app = create_app()


def run(host: str = "127.0.0.1", port: int = 8010) -> None:
    import uvicorn

    try:
        TRACE_PATH.write_text("", encoding="utf-8")
    except OSError:
        pass
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ComfyUI text-removal sidecar for the Photoshop plugin")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    run(args.host, args.port)
