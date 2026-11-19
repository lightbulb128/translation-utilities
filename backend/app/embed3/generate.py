"""On-demand mask filling shared by the editor and smart-import review.

The local models own the accelerator, so only one inference may run at a time.
Both the direct Fill command and queued import cleanup go through this lock.
"""

from __future__ import annotations

import threading

from ..inpaint import config as inpaint_config

# Editor fills and import cleanup share one accelerator slot.
generation_lock = threading.Lock()


def inpaint_options(
    model: str, *, seed: int = 0, prompt: str = "", flat_fill: bool = True,
    upsample_prompt: bool = False,
) -> dict:
    """Effective options for one region; defaults match the import review."""
    return {
        "seed": seed,
        "flatFill": flat_fill,
        "tileSize": inpaint_config.DEFAULT_TILE_SIZE,
        "tileContext": inpaint_config.DEFAULT_TILE_CONTEXT,
        "prompt": prompt or {
            "flux2": inpaint_config.DEFAULT_FLUX_PROMPT,
            "flux3": inpaint_config.DEFAULT_FLUX3_PROMPT,
        }.get(model, inpaint_config.DEFAULT_ROREM_PROMPT),
        "negativePrompt": inpaint_config.DEFAULT_ROREM_NEGATIVE if model == "rorem" else "",
        "upsamplePrompt": model == "flux3" and upsample_prompt,
    }
