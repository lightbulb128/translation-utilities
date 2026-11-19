"""Locations and environment knobs for the local text-removal models."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# ``.models/inpaint`` holds the five model bundles. VISION_MODEL_DIR retargets
# the whole local-model tree, so the two features share one disk location.
DEFAULT_MODEL_DIR = ROOT / ".models"
MODEL_DIR_ENV = "VISION_MODEL_DIR"
SD_CLI_ENV = "INPAINT_SD_CLI"
DEVICE_ENV = "VISION_DEVICE"
SD_CLI_VERSION = "master-1104-5dcfa79"
PUP_RUNTIME_VERSION = "b12531"

DEFAULT_TILE_SIZE = 512
DEFAULT_TILE_CONTEXT = 128
FLUX3_CONTEXT = 160
FLUX3_RESOLUTION = 1024
FLUX3_RECIPE_VERSION = 3
FLUX3_LORA_STRENGTH = 1.5
FLUX3_STEPS = 16
FLUX3_FLOW_SHIFT = 6.93
FLUX2_STEPS = 4
DEFAULT_FLUX_PROMPT = "Remove the text and reconstruct the artwork and background."
DEFAULT_FLUX3_PROMPT = (
    "A clean manga illustration with continuous original line work and background, "
    "empty speech bubbles, and no text or lettering."
)
FLUX3_INSTRUCTION = (
    "Outpaint the image: replace the solid gray areas with a seamless continuation "
    "of the scene, keeping the existing picture unchanged."
)
DEFAULT_ROREM_PROMPT = (
    "clean manga illustration, crisp black line art, flat colors, seamless original background, "
    "clean white speech bubble, no text"
)
DEFAULT_ROREM_NEGATIVE = (
    "text, letters, words, symbols, watermark, signature, blurry, smudged, dirty, gray artifacts, "
    "extra objects, photorealistic"
)


def pup_cli_path() -> Path | None:
    candidate = inpaint_dir() / "llama-cpp" / PUP_RUNTIME_VERSION / "llama-server.exe"
    return candidate if candidate.is_file() else None


def model_dir() -> Path:
    raw = os.environ.get(MODEL_DIR_ENV, "").strip()
    return Path(raw).expanduser().resolve() if raw else DEFAULT_MODEL_DIR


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


def inpaint_dir() -> Path:
    return model_dir() / "inpaint"


def crop_context(model: str) -> int:
    return FLUX3_CONTEXT if model == "flux3" else DEFAULT_TILE_CONTEXT


def sd_cli_path() -> Path | None:
    """Path to ``sd-cli`` if the diffusion runtime has been installed.

    ``INPAINT_SD_CLI`` wins, then the managed download, then ``PATH``. Returning
    ``None`` keeps the two generative options unavailable instead of failing the
    whole status endpoint.
    """
    raw = os.environ.get(SD_CLI_ENV, "").strip()
    if raw:
        candidate = Path(raw).expanduser()
        return candidate if candidate.is_file() else None
    managed_dir = inpaint_dir() / "sd-cpp" / SD_CLI_VERSION
    managed = managed_dir / "sd-cli.exe"
    try:
        version = (managed_dir / "runtime-version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        version = ""
    if managed.is_file() and version == SD_CLI_VERSION:
        return managed
    import shutil

    found = shutil.which("sd-cli") or shutil.which("sd-cli.exe")
    return Path(found) if found else None
