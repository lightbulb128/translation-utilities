"""Local layout/OCR model access for Step 4 (lazy, optional dependencies)."""

from .base import LayoutDetector, LayoutRegion, TextRecognizer, VisionUnavailable
from .config import device, model_dir
from .reading_order import sort_regions
from .registry import LLM_OPTION, detector_options, get_detector, get_recognizer, ocr_options, vision_status

__all__ = [
    "LLM_OPTION",
    "LayoutDetector",
    "LayoutRegion",
    "TextRecognizer",
    "VisionUnavailable",
    "device",
    "detector_options",
    "get_detector",
    "get_recognizer",
    "model_dir",
    "ocr_options",
    "sort_regions",
    "vision_status",
]
