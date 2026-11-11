"""Runtime configuration for the ComfyUI text-removal service.

Used by the Photoshop plugin sidecar (``patch_api.py``). Machine-specific values
live in the repo-root ``embed.json`` (gitignored, like ``models.json``);
``embed.example.json`` documents the shape.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "embed.json"
DEFAULT_WORKFLOW = ROOT / "backend" / "app" / "workflows" / "remove_text.api.json"


@dataclass(frozen=True)
class ComfyConfig:
    url: str = "http://127.0.0.1:8188"
    workflow: Path = DEFAULT_WORKFLOW
    timeout: float = 600.0
    padding: float = 0.08
    prompt: str = ""


def _as_path(value: object, base: Path) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(os.path.expandvars(value)).expanduser()
    if not path.is_absolute():
        path = base / path
    return path


def load_config() -> ComfyConfig:
    raw: dict = {}
    if CONFIG_PATH.is_file():
        try:
            parsed = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                raw = parsed
        except (OSError, json.JSONDecodeError):
            raw = {}

    comfy_raw = raw.get("comfy") if isinstance(raw.get("comfy"), dict) else {}
    workflow = _as_path(comfy_raw.get("workflow"), ROOT) or DEFAULT_WORKFLOW
    padding = comfy_raw.get("padding", 0.08)
    timeout = comfy_raw.get("timeout", 600)
    return ComfyConfig(
        url=str(comfy_raw.get("url") or "http://127.0.0.1:8188").rstrip("/"),
        workflow=workflow,
        timeout=float(timeout) if isinstance(timeout, (int, float)) else 600.0,
        padding=float(padding) if isinstance(padding, (int, float)) else 0.08,
        prompt=str(comfy_raw.get("prompt") or ""),
    )
