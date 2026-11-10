"""Model locations and execution device for the local vision models."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

DEFAULT_MODEL_DIR = ROOT / ".models"
DEVICE_ENV = "VISION_DEVICE"
MODEL_DIR_ENV = "VISION_MODEL_DIR"
DETECT_MAX_SIDE_ENV = "VISION_DETECT_MAX_SIDE"
DEFAULT_DETECT_MAX_SIDE = 1600
DETECT_MAX_SIDE_RANGE = (512, 4096)


def model_dir() -> Path:
    raw = os.environ.get(MODEL_DIR_ENV, "").strip()
    return Path(raw).expanduser().resolve() if raw else DEFAULT_MODEL_DIR


def detect_max_side() -> int:
    """Long edge the layout detector works at; boxes are scaled back to the source."""
    raw = os.environ.get(DETECT_MAX_SIDE_ENV, "").strip()
    if not raw:
        return DEFAULT_DETECT_MAX_SIDE
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_DETECT_MAX_SIDE
    low, high = DETECT_MAX_SIDE_RANGE
    return value if low <= value <= high else DEFAULT_DETECT_MAX_SIDE


def _preference() -> str:
    value = os.environ.get(DEVICE_ENV, "auto").strip().lower()
    return value if value in {"auto", "cuda", "cpu"} else "auto"


def device() -> str:
    """``cuda`` when a working CUDA torch build is present, otherwise ``cpu``."""
    if _preference() == "cpu":
        return "cpu"
    try:
        import torch
    except Exception:  # noqa: BLE001 - torch is optional
        return "cpu"
    try:
        if torch.cuda.is_available():
            return "cuda"
    except Exception:  # noqa: BLE001 - broken installs must fall back
        return "cpu"
    return "cpu"
