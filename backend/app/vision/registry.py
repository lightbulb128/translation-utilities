"""Registry of the selectable Step 4 detectors and OCR models."""

from __future__ import annotations

import importlib.util
import threading
from dataclasses import dataclass

from . import layout, ocr
from .base import LayoutDetector, TextRecognizer, VisionUnavailable
from .config import device, model_dir

LLM_OPTION = "llm"

_lock = threading.Lock()
_recognizers: dict[str, TextRecognizer] = {}


@dataclass(frozen=True)
class ModelOption:
    id: str
    label: str
    available: bool
    downloaded: bool
    loaded: bool
    detail: str | None = None


def detector_options(models_available: bool) -> list[ModelOption]:
    return [
        _local_option(
            layout.MODEL_ID,
            "Koharu Layout RF-DETR Seg 2XL (1152)",
            ("torch", "rfdetr", "safetensors", "huggingface_hub"),
            layout.installed(),
            layout._loaded is not None,
        ),
        _llm_option(models_available),
    ]


def ocr_options(models_available: bool) -> list[ModelOption]:
    baberu_root = model_dir() / ocr.BABERU_REPO
    return [
        _local_option(
            ocr.BaberuRecognizer.id,
            "Baberu OCR (115M, ONNX)",
            ("onnxruntime", "huggingface_hub"),
            all((baberu_root / name).is_file() for name in ocr.BABERU_FILES),
            ocr.BaberuRecognizer.id in _recognizers,
        ),
        _local_option(
            ocr.MangaRecognizer.id,
            "Manga OCR (Transformers)",
            ("torch", "transformers", "huggingface_hub"),
            _hf_cached(ocr.MANGA_REPO, "model.safetensors"),
            ocr.MangaRecognizer.id in _recognizers,
        ),
        _llm_option(models_available),
    ]


def vision_status(models_available: bool) -> dict:
    return {
        "modelDir": str(model_dir()),
        "device": device(),
        "detectors": [_as_dict(item) for item in detector_options(models_available)],
        "ocrModels": [_as_dict(item) for item in ocr_options(models_available)],
    }


def get_detector(option_id: str) -> LayoutDetector:
    if option_id == LLM_OPTION:
        raise VisionUnavailable("the vision LLM detector is served by the Responses API provider")
    if option_id != layout.MODEL_ID:
        raise VisionUnavailable(f"unknown layout detector {option_id!r}")
    return layout.get_detector()


def get_recognizer(option_id: str) -> TextRecognizer:
    if option_id == LLM_OPTION:
        raise VisionUnavailable("the vision LLM OCR fallback is served by the Responses API provider")
    if option_id not in (ocr.BaberuRecognizer.id, ocr.MangaRecognizer.id):
        raise VisionUnavailable(f"unknown OCR model {option_id!r}")
    with _lock:
        recognizer = _recognizers.get(option_id)
        if recognizer is None:
            recognizer = (
                ocr.BaberuRecognizer() if option_id == ocr.BaberuRecognizer.id else ocr.MangaRecognizer()
            )
            _recognizers[option_id] = recognizer
        return recognizer


def _as_dict(option: ModelOption) -> dict:
    return {
        "id": option.id,
        "label": option.label,
        "available": option.available,
        "downloaded": option.downloaded,
        "loaded": option.loaded,
        "detail": option.detail,
    }


def _llm_option(models_available: bool) -> ModelOption:
    return ModelOption(
        id=LLM_OPTION,
        label="Vision LLM (models.json)",
        available=models_available,
        downloaded=models_available,
        loaded=False,
        detail=None if models_available else "no readable models.json profile",
    )


def _local_option(
    option_id: str,
    label: str,
    modules: tuple[str, ...],
    downloaded: bool,
    loaded: bool,
) -> ModelOption:
    missing = [name for name in modules if not _has_module(name)]
    detail = None
    if missing:
        detail = "missing package(s): " + ", ".join(missing)
    elif not downloaded:
        detail = "weights download on first run"
    return ModelOption(
        id=option_id,
        label=label,
        available=not missing,
        downloaded=downloaded,
        loaded=loaded,
        detail=detail,
    )


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001 - a broken install must not break the status call
        return False


def _hf_cached(repo_id: str, filename: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache

        cached = try_to_load_from_cache(
            repo_id=repo_id, filename=filename, cache_dir=str(model_dir() / "hf")
        )
        return isinstance(cached, str)
    except Exception:  # noqa: BLE001 - optional dependency / offline
        return False
