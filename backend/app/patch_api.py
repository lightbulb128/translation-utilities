"""HTTP face of the text-removal black box, for the Photoshop plugin.

The UXP plugin in ``ps-plugin/`` asks this router for both halves of one job: first the padded crop
rectangle (``/plan``), then the pixels for it (``/remove``). Requests carry raw
pixels and no workspace, so the plugin works on any open document without a
gallery folder.

Run the sidecar on its own with ``python -m app.patch_api`` (127.0.0.1:8030 by default);
the full app in ``main.py`` mounts the same router on its own port.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import math
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from PIL import Image
import numpy as np

from .inpaint import registry as inpaint
from .inpaint import config
from .inpaint.pipeline import expand_bounds
from .inpaint.sd_cpp import InpaintRuntimeError
from . import config as app_config

# Guardrails for what a single plugin request may push through the model.
MAX_CROP_SIDE = 8192
MAX_CROP_PIXELS = 24_000_000
MODEL_TIMEOUT = 1800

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
    model: Literal["lama", "aot", "rorem", "flux2", "flux3"] = "lama"


class PatchRemoveRequest(BaseModel):
    cropWidth: int = Field(gt=0, le=MAX_CROP_SIDE)
    cropHeight: int = Field(gt=0, le=MAX_CROP_SIDE)
    inner: PatchBox
    channels: Literal[1, 3] = 3
    image: str
    mask: str | None = None
    model: Literal["lama", "aot", "rorem", "flux2", "flux3"] = "lama"
    prompt: str | None = Field(default=None, max_length=4000)
    seed: int = Field(default=0, ge=0, le=2147483647)
    flatFill: bool = True
    upsamplePrompt: bool = False
    tileSize: Literal[256, 512, 768, 1024] = 512


class PatchResult(BaseModel):
    patch: str
    width: int
    height: int
    channels: int
    seconds: float
    prompt: str
    model: str
    seed: int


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
    """Lazy model availability; no model is loaded just to open the panel."""
    models = inpaint.model_options()
    ready = any(model.available for model in models)
    return {
        "engine": "local-inpaint",
        "protocolVersion": 4,
        "ok": ready,
        "models": [asdict(model) for model in models],
        "defaultModel": inpaint.LAMA_ID,
        "message": "Local inpainting ready" if ready else "No inpainting model is available; install/download the local model dependencies.",
        "padding": 0,
        "context": config.DEFAULT_TILE_CONTEXT,
        "prompts": {
            "rorem": config.DEFAULT_ROREM_PROMPT,
            "flux2": config.DEFAULT_FLUX_PROMPT,
            "flux3": config.DEFAULT_FLUX3_PROMPT,
        },
        "timeout": MODEL_TIMEOUT,
        "maxSide": MAX_CROP_SIDE,
    }


@router.post("/plan")
def patch_plan(request: PatchPlanRequest) -> dict:
    """Where the plugin should read pixels for a selection, and where the box sits.

    Keep the shared tiler's context margin, without resizing to a model bucket.
    """
    padding = request.padding if request.padding is not None else 0
    box = request.box
    if box.x < 0 or box.y < 0 or box.x + box.w > request.pageWidth or box.y + box.h > request.pageHeight:
        raise HTTPException(status_code=422, detail="selection lies outside the page")
    context = max(config.crop_context(request.model), math.ceil(max(box.w, box.h) * padding))
    left, top, right, bottom = expand_bounds(
        (box.x, box.y, box.x + box.w, box.y + box.h),
        request.pageWidth, request.pageHeight, context,
    )
    width, height = right - left, bottom - top
    if width > MAX_CROP_SIDE or height > MAX_CROP_SIDE or width * height > MAX_CROP_PIXELS:
        raise HTTPException(
            status_code=422,
            detail=f"selection is too large to send ({width}x{height}); select a smaller region",
        )
    return {
        "crop": {"x": left, "y": top, "w": width, "h": height},
        "inner": box.model_dump(),
        "padding": padding,
        "context": context,
    }


@router.post("/remove")
def patch_remove(request: PatchRemoveRequest) -> PatchResult:
    """Inpaint a selection through the shared models; return its raw bounding-box pixels."""
    if request.cropWidth * request.cropHeight > MAX_CROP_PIXELS:
        raise HTTPException(status_code=422, detail="crop exceeds the 24 MP limit; select a smaller region")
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
    pixels = np.asarray(image.convert("RGB"))
    mask = np.zeros((request.cropHeight, request.cropWidth), dtype=np.uint8)
    if request.mask is None:
        mask[inner.y:inner.y + inner.h, inner.x:inner.x + inner.w] = 255
    else:
        try:
            mask_bytes = base64.b64decode(request.mask, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"cannot decode selection mask: {exc}") from exc
        if len(mask_bytes) != inner.w * inner.h:
            raise HTTPException(status_code=422, detail="selection mask byte count differs from the inner box")
        selected = np.frombuffer(mask_bytes, dtype=np.uint8).reshape(inner.h, inner.w)
        if not (selected >= 127).any():
            raise HTTPException(status_code=422, detail="selection mask is empty")
        mask[inner.y:inner.y + inner.h, inner.x:inner.x + inner.w] = selected
    prompt = ""
    if request.model in (inpaint.ROREM_ID, inpaint.FLUX2_ID, inpaint.FLUX3_ID):
        default = {
            inpaint.ROREM_ID: config.DEFAULT_ROREM_PROMPT,
            inpaint.FLUX2_ID: config.DEFAULT_FLUX_PROMPT,
            inpaint.FLUX3_ID: config.DEFAULT_FLUX3_PROMPT,
        }[request.model]
        prompt = (request.prompt or "").strip() or default
    options: dict[str, object] = {
        "seed": request.seed, "flatFill": request.flatFill,
        "timeout": MODEL_TIMEOUT, "tileSize": request.tileSize,
        "upsamplePrompt": request.model == "flux3" and request.upsamplePrompt,
    }
    if prompt:
        options["prompt"] = prompt

    started = time.perf_counter()
    try:
        generated = inpaint.remove_mask(pixels, mask, request.model, options)
    except inpaint.InpaintUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InpaintRuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    seconds = time.perf_counter() - started

    if generated.shape != pixels.shape or generated.dtype != np.uint8:
        raise HTTPException(status_code=502, detail="inpainting returned invalid patch pixels")
    patch = Image.fromarray(generated[inner.y:inner.y + inner.h, inner.x:inner.x + inner.w]).convert(mode)
    return PatchResult(
        patch=base64.b64encode(patch.tobytes()).decode("ascii"),
        width=patch.width,
        height=patch.height,
        channels=len(patch.getbands()),
        seconds=round(seconds, 2),
        prompt=prompt,
        model=request.model,
        seed=request.seed,
    )


def create_app():
    """The plugin-only sidecar: this router and nothing else."""
    from fastapi import FastAPI

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        app_config.load_config()
        yield

    sidecar = FastAPI(title="Local text removal for Photoshop", version="0.2.0", lifespan=lifespan)
    sidecar.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    sidecar.include_router(router)
    return sidecar


app = create_app()


def run(host: str = "127.0.0.1", port: int | None = None) -> None:
    import uvicorn

    try:
        TRACE_PATH.write_text("", encoding="utf-8")
    except OSError:
        pass
    defaults = app_config.load_config().server
    uvicorn.run(app, host=host, port=defaults.port if port is None else port, log_level="info")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local inpainting sidecar for the Photoshop plugin")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    run(args.host, args.port)
