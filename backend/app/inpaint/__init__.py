"""Local mask-filling for manga lettering removal."""

from .registry import (
    AOT_ID,
    FLUX2_ID,
    FLUX3_ID,
    LAMA_ID,
    MODEL_IDS,
    ROREM_ID,
    InpaintUnavailable,
    get_model,
    model_options,
    remove_mask,
    status,
    unload,
)

__all__ = [
    "AOT_ID",
    "FLUX2_ID",
    "FLUX3_ID",
    "LAMA_ID",
    "MODEL_IDS",
    "ROREM_ID",
    "InpaintUnavailable",
    "get_model",
    "model_options",
    "remove_mask",
    "status",
    "unload",
]
