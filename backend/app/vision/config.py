"""Model locations and execution device for the local vision models."""

from __future__ import annotations

from ..config import device, load_config, model_dir


def detect_max_side() -> int:
    """Long edge the layout detector works at; boxes are scaled back to the source."""
    return load_config().vision.detectionMaxSide
