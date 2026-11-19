"""Selectable local text-removal models."""

from __future__ import annotations

import importlib.util
import threading
from dataclasses import dataclass
from typing import Any

import numpy as np

from . import config, sd_server
from .download import AOT, FLUX2_FILES, FLUX3_FILES, LAMA, ROREM_FILES
from .pipeline import inpaint_region, inpaint_tiled

LAMA_ID = "lama"
AOT_ID = "aot"
ROREM_ID = "rorem"
FLUX2_ID = "flux2"
FLUX3_ID = "flux3"
MODEL_IDS = (LAMA_ID, AOT_ID, ROREM_ID, FLUX2_ID, FLUX3_ID)

_lock = threading.Lock()
_models: dict[str, Any] = {}


class InpaintUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelOption:
    id: str
    label: str
    available: bool
    downloaded: bool
    loaded: bool
    generative: bool
    detail: str | None = None


def model_options() -> list[ModelOption]:
    torch_ready = _has_modules("torch", "safetensors", "huggingface_hub")
    runtime_ready = config.sd_cli_path() is not None
    return [
        _option(
            LAMA_ID,
            "LaMa Manga",
            torch_ready,
            LAMA.local_path().is_file(),
            False,
            _missing("torch", "safetensors", "huggingface_hub")
            or (None if LAMA.local_path().is_file() else "weights download on first run"),
        ),
        _option(
            AOT_ID,
            "AOT Inpainting",
            torch_ready,
            AOT.local_path().is_file(),
            False,
            _missing("torch", "safetensors", "huggingface_hub")
            or (None if AOT.local_path().is_file() else "weights download on first run"),
        ),
        _option(
            ROREM_ID,
            "RORem mixed (SDXL, generative)",
            runtime_ready and _has_modules("huggingface_hub"),
            runtime_ready and all(item.local_path().is_file() for item in ROREM_FILES),
            False,
            _runtime_detail()
            or (
                None
                if all(item.local_path().is_file() for item in ROREM_FILES)
                else "weights download on first run"
            ),
        ),
        _option(
            FLUX2_ID,
            "FLUX.2 Klein 4B (generative)",
            runtime_ready and _has_modules("huggingface_hub"),
            runtime_ready and all(item.local_path().is_file() for item in FLUX2_FILES),
            False,
            _runtime_detail()
            or (
                None
                if all(item.local_path().is_file() for item in FLUX2_FILES)
                else "weights download on first run"
            ),
        ),
        _option(
            FLUX3_ID,
            "FLUX.3 Klein Q4_K + Outpaint LoRA",
            runtime_ready and _has_modules("huggingface_hub"),
            runtime_ready and all(item.local_path().is_file() for item in FLUX3_FILES),
            False,
            _runtime_detail()
            or (
                None
                if all(item.local_path().is_file() for item in FLUX3_FILES)
                else "weights download on first run; accept the flux-3-image-klein-comfy license on Hugging Face for the VAE and text encoder"
            ),
        ),
    ]


def status() -> dict:
    return {
        "modelDir": str(config.inpaint_dir()),
        "device": config.device(),
        "sdCli": str(config.sd_cli_path()) if config.sd_cli_path() else None,
        "models": [
            {
                "id": option.id,
                "label": option.label,
                "available": option.available,
                "downloaded": option.downloaded,
                "loaded": option.id in _models,
                "generative": option.generative,
                "detail": option.detail,
            }
            for option in model_options()
        ],
        "defaults": {
            "model": LAMA_ID,
            "tileSize": config.DEFAULT_TILE_SIZE,
            "tileContext": config.DEFAULT_TILE_CONTEXT,
            "prompt": config.DEFAULT_FLUX_PROMPT,
            "negativePrompt": config.DEFAULT_ROREM_NEGATIVE,
        },
        # FLUX.2/FLUX.3 stay resident in a shared server between requests.
        "runtime": sd_server.status(),
    }


def get_model(model_id: str):
    if model_id not in MODEL_IDS:
        raise InpaintUnavailable(f"unknown inpainting model {model_id!r}")
    with _lock:
        model = _models.get(model_id)
        if model is not None:
            return model
        option = next(item for item in model_options() if item.id == model_id)
        if not option.available:
            raise InpaintUnavailable(option.detail or f"{model_id} is not available")
        if model_id in (LAMA_ID, AOT_ID):
            from .download import ensure_file
            from .torch_models import TorchInpaintModel

            weights = LAMA if model_id == LAMA_ID else AOT
            model = TorchInpaintModel(model_id, ensure_file(weights))
        else:
            from .sd_cpp import SdCppModel

            model = SdCppModel(model_id)
            model.ensure_ready()
        _models[model_id] = model
        return model


def unload(model_id: str | None = None) -> None:
    """Release a model. ``None`` also frees the resident FLUX server."""
    with _lock:
        if model_id is None:
            _models.clear()
        else:
            _models.pop(model_id, None)
    # Small models never share the FLUX server, so they must not evict it.
    sd_server.unload(model_id)


def remove_mask(
    image: np.ndarray,
    mask: np.ndarray,
    model_id: str = LAMA_ID,
    options: dict[str, Any] | None = None,
) -> np.ndarray:
    model = get_model(model_id)
    options = options or {}
    if model_id == FLUX3_ID:
        return inpaint_region(
            image, mask, lambda crop, selected: model.run(crop, selected, options),
            bool(options.get("flatFill", True)), progress_label="FLUX.3",
        )
    return inpaint_tiled(
        image,
        mask,
        lambda tile_image, tile_mask: model.run(tile_image, tile_mask, options),
        int(options.get("tileSize") or config.DEFAULT_TILE_SIZE),
        int(options.get("tileContext") or config.DEFAULT_TILE_CONTEXT),
        bool(options.get("flatFill", True)),
        progress_label={
            LAMA_ID: "LaMa",
            AOT_ID: "AOT",
            ROREM_ID: "RORem",
            FLUX2_ID: "FLUX.2",
            FLUX3_ID: "FLUX.3",
        }[model_id],
    )


def _option(model_id, label, available, downloaded, loaded, detail) -> ModelOption:
    return ModelOption(
        id=model_id,
        label=label,
        available=available,
        downloaded=downloaded,
        loaded=loaded,
        generative=model_id in (ROREM_ID, FLUX2_ID, FLUX3_ID),
        detail=detail,
    )


def _runtime_detail() -> str | None:
    missing = _missing("huggingface_hub")
    if missing:
        return missing
    if config.sd_cli_path() is None:
        return "download the stable-diffusion.cpp runtime on first run"
    return None


def _missing(*modules: str) -> str | None:
    missing = [name for name in modules if not _has_module(name)]
    return "missing package(s): " + ", ".join(missing) if missing else None


def _has_modules(*modules: str) -> bool:
    return all(_has_module(name) for name in modules)


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001 - a broken install must not break status
        return False
