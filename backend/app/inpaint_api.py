"""HTTP API for the local mask-filling models.

This PNG interface accepts source pixels plus a grayscale mask (white = replace),
a model id and optional settings, returning a base64 PNG of the finished section.
The Photoshop sidecar uses a raw-pixel facade over the same ``remove_mask``
pipeline so the UXP sandbox needs no PNG codec.
"""

from __future__ import annotations

import base64
import binascii
import io
import time
from typing import Literal

from fastapi import APIRouter, HTTPException
from PIL import Image
from pydantic import BaseModel, Field

from .inpaint import InpaintUnavailable, remove_mask, status, unload
from .inpaint.sd_cpp import InpaintRuntimeError

MAX_SIDE = 16384
MAX_PIXELS = 80_000_000

router = APIRouter(prefix="/api/inpaint", tags=["inpaint"])


class InpaintRemoveRequest(BaseModel):
    model: Literal["lama", "aot", "rorem", "flux2", "flux3"] = "lama"
    image: str
    mask: str
    prompt: str | None = None
    upsamplePrompt: bool = False
    negativePrompt: str | None = None
    steps: int | None = Field(default=None, ge=1, le=200)
    guidanceScale: float | None = Field(default=None, gt=0.0, le=50.0)
    strength: float | None = Field(default=None, gt=0.0, le=1.0)
    resolution: Literal[512, 1024] | None = None
    seed: int | None = None
    tileSize: int | None = Field(default=None, ge=64, le=2048)
    tileContext: int | None = Field(default=None, ge=0, le=1024)
    flatFill: bool = True
    timeout: float | None = Field(default=None, gt=0.0)


class InpaintUnloadRequest(BaseModel):
    model: str | None = None


def _decode(value: str, label: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"cannot decode {label}: {exc}") from exc


def _load_image(value: str, label: str) -> Image.Image:
    data = _decode(value, label)
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001 - PIL raises several decode errors
        raise HTTPException(status_code=422, detail=f"cannot read {label}: {exc}") from exc
    if image.width > MAX_SIDE or image.height > MAX_SIDE or image.width * image.height > MAX_PIXELS:
        raise HTTPException(status_code=422, detail=f"{label} is too large ({image.width}x{image.height})")
    return image


@router.get("/status")
def inpaint_status() -> dict:
    return status()


@router.post("/unload")
def inpaint_unload(request: InpaintUnloadRequest) -> dict:
    unload(request.model)
    return {"ok": True}


@router.post("/remove")
def inpaint_remove(request: InpaintRemoveRequest) -> dict:
    source = _load_image(request.image, "image").convert("RGB")
    mask_image = _load_image(request.mask, "mask").convert("L")
    if mask_image.size != source.size:
        raise HTTPException(
            status_code=422,
            detail=f"image and mask dimensions differ: {source.size} vs {mask_image.size}",
        )
    options = {
        "prompt": request.prompt,
        "upsamplePrompt": request.upsamplePrompt,
        "negativePrompt": request.negativePrompt,
        "steps": request.steps,
        "guidanceScale": request.guidanceScale,
        "strength": request.strength,
        "resolution": request.resolution,
        "seed": request.seed,
        "tileSize": request.tileSize,
        "tileContext": request.tileContext,
        "flatFill": request.flatFill,
        "timeout": request.timeout,
    }
    started = time.perf_counter()
    try:
        import numpy as np

        result = remove_mask(
            np.asarray(source),
            np.asarray(mask_image),
            request.model,
            {key: value for key, value in options.items() if value is not None},
        )
    except InpaintUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except InpaintRuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    seconds = time.perf_counter() - started

    output = Image.fromarray(result, mode="RGB")
    buffer = io.BytesIO()
    output.save(buffer, format="PNG")
    return {
        "image": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "width": output.width,
        "height": output.height,
        "model": request.model,
        "seconds": round(seconds, 3),
    }
