"""Runtime configuration for Step 5: the ComfyUI removal service and the font.

Machine-specific values live in the repo-root ``embed.json`` (gitignored, like
``models.json``); ``embed.example.json`` documents the shape.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "embed.json"
DEFAULT_WORKFLOW = ROOT / "backend" / "app" / "workflows" / "remove_text.api.json"

FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msgothic.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


@dataclass(frozen=True)
class ComfyConfig:
    url: str = "http://127.0.0.1:8188"
    workflow: Path = DEFAULT_WORKFLOW
    timeout: float = 600.0
    padding: float = 0.08
    prompt: str = ""


@dataclass(frozen=True)
class TextConfig:
    font: Path | None = None
    # PostScript name (nameID 6) read from the font file; this is what Photoshop
    # matches against installed fonts. ``psd_font_name`` is the fallback.
    postscript_name: str = "MicrosoftYaHei"
    psd_font_name: str = "MicrosoftYaHei"
    font_family: str = ""
    font_type: int = 1
    font_script: int = 3
    include_text_engine: bool = False
    # Glyph size, in document pixels, for text layers seeded from the Step 4
    # annotations. Zero or less means "size each layer to fill its bubble".
    default_font_size: float = 12.0


@dataclass(frozen=True)
class EmbedConfig:
    comfy: ComfyConfig = field(default_factory=ComfyConfig)
    text: TextConfig = field(default_factory=TextConfig)


def font_metadata(path: Path | None) -> dict[str, object]:
    """PostScript name, family and CoolType font flags read from a font file."""
    info: dict[str, object] = {
        "postscript": "",
        "family": "",
        "font_type": 1,
        "font_script": 3,
    }
    if path is None or not path.is_file():
        return info
    try:
        from fontTools.ttLib import TTFont

        with TTFont(str(path), lazy=True, fontNumber=0) as font:
            postscript = ""
            family = ""
            for record in font["name"].names:
                if record.nameID == 6 and not postscript:
                    postscript = record.toUnicode()
                elif record.nameID == 1 and not family:
                    family = record.toUnicode()

            if "glyf" in font:
                font_type = 1  # TrueType outlines
            else:
                font_type = 0
                try:
                    cff = font["CFF "].cff
                    if any(hasattr(top, "ROS") for top in cff.topDictIndex):
                        font_type = 2  # CID-keyed CFF, like Photoshop reports for KozGo
                except Exception:  # noqa: BLE001
                    pass

            script = 0
            try:
                cmap = font.getBestCmap() or {}
                if 0x4E2D in cmap:  # 中: CJK
                    script = 3
            except Exception:  # noqa: BLE001
                script = 3

            info.update(
                postscript=postscript,
                family=family,
                font_type=font_type,
                font_script=script,
            )
    except Exception:  # noqa: BLE001 - a broken font must not break export
        return info
    return info


def _first_existing(candidates: tuple[str, ...]) -> Path | None:
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            return path
    return None


def _as_path(value: object, base: Path) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(os.path.expandvars(value)).expanduser()
    if not path.is_absolute():
        path = base / path
    return path


def load_config() -> EmbedConfig:
    raw: dict = {}
    if CONFIG_PATH.is_file():
        try:
            parsed = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                raw = parsed
        except (OSError, json.JSONDecodeError):
            raw = {}

    comfy_raw = raw.get("comfy") if isinstance(raw.get("comfy"), dict) else {}
    text_raw = raw.get("text") if isinstance(raw.get("text"), dict) else {}

    workflow = _as_path(comfy_raw.get("workflow"), ROOT) or DEFAULT_WORKFLOW
    padding = comfy_raw.get("padding", 0.08)
    timeout = comfy_raw.get("timeout", 600)
    comfy = ComfyConfig(
        url=str(comfy_raw.get("url") or "http://127.0.0.1:8188").rstrip("/"),
        workflow=workflow,
        timeout=float(timeout) if isinstance(timeout, (int, float)) else 600.0,
        padding=float(padding) if isinstance(padding, (int, float)) else 0.08,
        prompt=str(comfy_raw.get("prompt") or ""),
    )

    font = _as_path(text_raw.get("font"), ROOT) or _first_existing(FONT_CANDIDATES)
    configured = text_raw.get("psdFontName")
    fallback = str(configured) if isinstance(configured, str) and configured.strip() else "MicrosoftYaHei"
    meta = font_metadata(font)
    size = text_raw.get("defaultFontSize", 12)
    text = TextConfig(
        font=font,
        postscript_name=str(meta["postscript"] or fallback),
        psd_font_name=fallback,
        font_family=str(meta["family"]),
        font_type=int(text_raw.get("psdFontType", meta["font_type"]) or 0),
        font_script=int(text_raw.get("psdFontScript", meta["font_script"]) or 0),
        include_text_engine=bool(text_raw.get("includeTextEngine", False)),
        default_font_size=float(size) if isinstance(size, (int, float)) else 12.0,
    )
    return EmbedConfig(comfy=comfy, text=text)
