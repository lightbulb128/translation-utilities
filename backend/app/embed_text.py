"""Vertical CJK text layout.

Every text layer is vertical: manga dialogue reads top-to-bottom, columns run
right-to-left. This module is the single source of truth for glyph placement,
so the editor preview and the PSD pixel data agree.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


@dataclass(frozen=True)
class TextLayout:
    columns: tuple[str, ...]
    col_width: float
    row_height: float
    width: int
    height: int


def columns_of(text: str) -> tuple[str, ...]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    columns = normalized.split("\n")
    while len(columns) > 1 and not columns[-1].strip():
        columns.pop()
    return tuple(columns)


def layout_text(text: str, font_size: float, line_height: float, column_gap: float) -> TextLayout:
    columns = columns_of(text)
    col_width = font_size * (1.0 + max(0.0, column_gap))
    row_height = font_size * max(0.05, line_height)
    rows = max((len(column) for column in columns), default=0)
    width = max(1, math.ceil(len(columns) * col_width)) if rows else max(1, math.ceil(font_size))
    height = max(1, math.ceil(rows * row_height)) if rows else max(1, math.ceil(row_height))
    return TextLayout(columns=columns, col_width=col_width, row_height=row_height, width=width, height=height)


def parse_color(value: str) -> tuple[int, int, int]:
    cleaned = value.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(char * 2 for char in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"invalid color: {value}")
    return tuple(int(cleaned[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]


def to_gray(color: tuple[int, int, int]) -> tuple[int, int, int]:
    value = round(0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2])
    return (value, value, value)


def _font(font_path: Path, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(font_path), max(1, int(round(size))))


def render_text_png(
    *,
    text: str,
    font_size: float,
    line_height: float,
    column_gap: float,
    color: str,
    font_path: Path,
    cache_dir: Path | None = None,
) -> tuple[bytes, TextLayout]:
    """Render one text layer to a transparent PNG."""
    metrics = layout_text(text, font_size, line_height, column_gap)
    if not text.strip():
        return _encode(Image.new("RGBA", (metrics.width, metrics.height), (0, 0, 0, 0))), metrics

    image = Image.new("RGBA", (metrics.width, metrics.height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font = _font(font_path, font_size)
    fill = (*parse_color(color), 255)
    total_columns = len(metrics.columns)
    for index, column in enumerate(metrics.columns):
        # First column sits on the right; later columns march leftwards.
        left = (total_columns - 1 - index) * metrics.col_width
        center_x = left + metrics.col_width / 2
        for row, char in enumerate(column):
            if char.isspace():
                continue
            center_y = row * metrics.row_height + metrics.row_height / 2
            draw.text((center_x, center_y), char, font=font, fill=fill, anchor="mm")

    data = _encode(image)
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        target = cache_dir / f"{_cache_key(text, font_size, line_height, column_gap, color, font_path)}.png"
        if not target.is_file():
            temp = target.with_suffix(".tmp.png")
            temp.write_bytes(data)
            temp.replace(target)
    return data, metrics


def _encode(image: Image.Image) -> bytes:
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _cache_key(
    text: str,
    font_size: float,
    line_height: float,
    column_gap: float,
    color: str,
    font_path: Path,
) -> str:
    try:
        stamp = font_path.stat().st_mtime_ns
    except OSError:
        stamp = 0
    payload = f"{text}\x00{font_size}\x00{line_height}\x00{column_gap}\x00{color}\x00{font_path}\x00{stamp}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:20]
