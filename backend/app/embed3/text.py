"""CJK text layout and rasterisation for Embed v3.

Pillow cannot apply OpenType features without Raqm, so vertical punctuation
would come out as centred horizontal forms. This module shapes with HarfBuzz
(``direction="ttb"`` plus ``vert``/``vrt2``) and rasterises glyph ids with
FreeType, which gives real vertical advances and outlines for border rings.

Layout rules:
  * one typed newline starts a new column (vertical) or line (horizontal);
  * no automatic wrapping - the operator controls line breaks;
  * vertical columns run top-to-bottom and march right to left;
  * border widths are fixed document pixels, outermost ring first;
  * rotation is applied to the whole block around its top-centre, and the
    returned bitmap is tight around the rotated ink.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Sequence

import cv2
import freetype
import numpy as np
import uharfbuzz as hb
from PIL import Image

from .fonts import FontFace

ENGINE_VERSION = 2
MIN_FONT_SIZE = 4.0
MAX_FONT_SIZE = 1200.0
LOAD_FLAGS = freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_NORMAL
# These are layout forms, never a user-facing ligature choice.
VERTICAL_FORMS = ("vert", "vrt2")


def parse_color(value: str) -> tuple[int, int, int]:
    cleaned = str(value).strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(char * 2 for char in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"invalid color: {value}")
    return tuple(int(cleaned[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]


@dataclass(frozen=True)
class Glyph:
    gid: int
    x_advance: float
    y_advance: float
    x_offset: float
    y_offset: float
    char: str


@dataclass(frozen=True)
class TextBlock:
    image: Image.Image  # RGBA, rotated and cropped to its ink / rotated bounds
    anchor_x: float  # position of the top-centre anchor inside `image`
    anchor_y: float
    width: int
    height: int
    size: float
    columns: int
    glyphs: int


@dataclass(frozen=True)
class Plan:
    columns: int
    width: float
    height: float
    extent: float


def _shape(
    face: FontFace,
    text: str,
    size: float,
    vertical: bool,
    features: Sequence[str],
) -> list[Glyph]:
    if not text:
        return []
    scale = max(1, int(round(size * 64)))
    tags = {tag: True for tag in features}
    if vertical:
        # Vertical layout forms are mandatory, not optional ligatures.
        for tag in VERTICAL_FORMS:
            if tag in face.info.features:
                tags[tag] = True
    else:
        for tag in VERTICAL_FORMS:
            tags.pop(tag, None)
    with face.lock:
        face.hb_font.scale = (scale, scale)
        face.hb_font.ptem = float(size)
        buffer = hb.Buffer()
        buffer.add_str(text)
        buffer.guess_segment_properties()
        buffer.direction = "ttb" if vertical else "ltr"
        hb.shape(face.hb_font, buffer, tags)
        infos = list(buffer.glyph_infos)
        positions = list(buffer.glyph_positions)
    return [
        Glyph(
            gid=info.codepoint,
            x_advance=pos.x_advance / 64.0,
            y_advance=pos.y_advance / 64.0,
            x_offset=pos.x_offset / 64.0,
            y_offset=pos.y_offset / 64.0,
            char=text[info.cluster : info.cluster + 1],
        )
        for info, pos in zip(infos, positions)
    ]


def _advance(glyph: Glyph, vertical: bool, letter_spacing: float) -> float:
    return (abs(glyph.y_advance) if vertical else glyph.x_advance) + letter_spacing


def paragraphs(text: str) -> list[str]:
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n")
    rows = normalized.split("\n")
    while len(rows) > 1 and not rows[-1].strip():
        rows.pop()
    return rows or [""]


def plan(
    face: FontFace,
    text: str,
    *,
    size: float,
    vertical: bool = True,
    features: Sequence[str] = (),
    line_height: float = 1.0,
    letter_spacing: float = 0.0,
) -> tuple[Plan, list[list[Glyph]]]:
    size = max(MIN_FONT_SIZE, float(size))
    pitch = size * max(0.2, line_height)
    columns = [
        _shape(face, row, size, vertical, features)
        for row in paragraphs(text)
    ]
    extents = [sum(_advance(glyph, vertical, letter_spacing) for glyph in column) for column in columns]
    extent = max(extents) if extents else size
    if vertical:
        width, height = pitch * len(columns), extent
    else:
        width, height = extent, pitch * len(columns)
    return (
        Plan(columns=len(columns), width=width, height=height, extent=extent),
        columns,
    )


def _rasterise(
    face: FontFace,
    columns: list[list[Glyph]],
    *,
    size: float,
    vertical: bool,
    pitch: float,
    letter_spacing: float,
    pad: int,
) -> np.ndarray:
    extents = [sum(_advance(glyph, vertical, letter_spacing) for glyph in column) for column in columns]
    extent = max(extents) if extents else size
    slack = int(math.ceil(size * 0.6))
    if vertical:
        canvas_w = int(math.ceil(pitch * len(columns))) + pad * 2 + slack
        canvas_h = int(math.ceil(extent)) + pad * 2 + slack
    else:
        canvas_w = int(math.ceil(extent)) + pad * 2 + slack
        canvas_h = int(math.ceil(pitch * len(columns))) + pad * 2 + slack
    canvas = np.zeros((max(1, canvas_h), max(1, canvas_w)), np.uint8)
    char_size = max(1, int(round(size * 64)))
    # HarfBuzz reports vertical runs around a centre line: x offsets are half an
    # em and y offsets place the glyph inside its cell, so the pen starts at the
    # column centre and the top of the first cell.
    if vertical:
        origin_x = float(pad) + pitch / 2.0
        origin_y = float(pad)
    else:
        origin_x = float(pad)
        origin_y = float(pad) + size

    with face.lock:
        ft = face.ft_face
        ft.set_char_size(char_size)
        for index, column in enumerate(columns):
            pen_x = origin_x + ((len(columns) - 1 - index) * pitch if vertical else 0.0)
            pen_y = origin_y + (index * pitch if not vertical else 0.0)
            for glyph in column:
                if glyph.gid:
                    ft.load_glyph(glyph.gid, LOAD_FLAGS)
                    bitmap = ft.glyph.bitmap
                    if bitmap.width and bitmap.rows:
                        rows = np.asarray(bitmap.buffer, dtype=np.uint8).reshape(bitmap.rows, bitmap.pitch)
                        cell = rows[:, : bitmap.width]
                        left = int(round(pen_x + glyph.x_offset + ft.glyph.bitmap_left))
                        top = int(round(pen_y - glyph.y_offset - ft.glyph.bitmap_top))
                        _blit_max(canvas, cell, left, top)
                if vertical:
                    pen_y += _advance(glyph, vertical, letter_spacing)
                else:
                    pen_x += _advance(glyph, vertical, letter_spacing)
    return canvas


def _blit_max(canvas: np.ndarray, cell: np.ndarray, left: int, top: int) -> None:
    height, width = cell.shape
    x0, y0 = max(0, left), max(0, top)
    x1, y1 = min(canvas.shape[1], left + width), min(canvas.shape[0], top + height)
    if x1 <= x0 or y1 <= y0:
        return
    sub = cell[y0 - top : y1 - top, x0 - left : x1 - left]
    np.maximum(canvas[y0:y1, x0:x1], sub, out=canvas[y0:y1, x0:x1])


def _compose(ink: np.ndarray, borders: Sequence[tuple[str, float]], color: str) -> np.ndarray:
    """Source-over stack; each border width is measured from the glyph edge.

    List order is outermost first, so ``[("#ffffff", 9), ("#000000", 4)]`` paints
    a 9 px white halo and then a 4 px black outline inside it.
    """
    rgba = np.zeros((ink.shape[0], ink.shape[1], 4), np.uint8)
    if borders:
        distance = cv2.distanceTransform((ink == 0).astype(np.uint8), cv2.DIST_L2, 3)
        for border_color, width in borders:
            if width <= 0:
                continue
            _paint(rgba, np.clip(float(width) - distance, 0.0, 1.0), parse_color(border_color))
    _paint(rgba, ink.astype(np.float32) / 255.0, parse_color(color))
    return rgba


def _paint(rgba: np.ndarray, coverage: np.ndarray, color: tuple[int, int, int]) -> None:
    source = np.clip(coverage, 0.0, 1.0)
    dest_alpha = rgba[..., 3].astype(np.float32) / 255.0
    out_alpha = source + dest_alpha * (1.0 - source)
    safe = np.maximum(out_alpha, 1e-6)
    for channel in range(3):
        src = color[channel] / 255.0
        dest = rgba[..., channel].astype(np.float32) / 255.0
        blended = (src * source + dest * dest_alpha * (1.0 - source)) / safe
        rgba[..., channel] = np.clip(blended * 255.0, 0, 255).astype(np.uint8)
    rgba[..., 3] = np.clip(out_alpha * 255.0, 0, 255).astype(np.uint8)


def _ink_box(ink: np.ndarray) -> tuple[int, int, int, int] | None:
    mask = ink > 0
    if not mask.any():
        return None
    rows = np.nonzero(mask.any(axis=1))[0]
    cols = np.nonzero(mask.any(axis=0))[0]
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def render(
    face: FontFace,
    text: str,
    *,
    size: float,
    vertical: bool = True,
    features: Sequence[str] = (),
    line_height: float = 1.0,
    letter_spacing: float = 0.0,
    color: str = "#000000",
    borders: Sequence[tuple[str, float]] = (),
    rotation: float = 0.0,
) -> TextBlock:
    """Shape, rasterise and rotate one text block. Never raises on overflow."""
    if not str(text).strip():
        return TextBlock(
            image=Image.new("RGBA", (1, 1), (0, 0, 0, 0)),
            anchor_x=0.5,
            anchor_y=0.0,
            width=1,
            height=1,
            size=max(MIN_FONT_SIZE, float(size)),
            columns=0,
            glyphs=0,
        )
    plan_info, columns = plan(
        face,
        text,
        size=size,
        vertical=vertical,
        features=features,
        line_height=line_height,
        letter_spacing=letter_spacing,
    )
    border_width = max((float(width) for _color, width in borders), default=0.0)
    pad = int(math.ceil(border_width)) + 2
    ink = _rasterise(
        face,
        columns,
        size=max(MIN_FONT_SIZE, float(size)),
        vertical=vertical,
        pitch=max(MIN_FONT_SIZE, float(size)) * max(0.2, line_height),
        letter_spacing=letter_spacing,
        pad=pad,
    )
    box = _ink_box(ink)
    if box is None:
        return TextBlock(
            image=Image.new("RGBA", (1, 1), (0, 0, 0, 0)),
            anchor_x=0.5,
            anchor_y=0.0,
            width=1,
            height=1,
            size=max(MIN_FONT_SIZE, float(size)),
            columns=plan_info.columns,
            glyphs=0,
        )
    left, top, right, bottom = box
    margin = int(math.ceil(border_width)) + 1
    ink = ink[max(0, top - margin) : bottom + margin, max(0, left - margin) : right + margin].copy()
    image = Image.fromarray(_compose(ink, borders, color), "RGBA")
    anchor_x = image.width / 2.0
    anchor_y = 0.0
    if rotation:
        image, anchor_x, anchor_y = _rotate_about_top_centre(image, rotation)
    return TextBlock(
        image=image,
        anchor_x=anchor_x,
        anchor_y=anchor_y,
        width=image.width,
        height=image.height,
        size=max(MIN_FONT_SIZE, float(size)),
        columns=plan_info.columns,
        glyphs=sum(len(column) for column in columns),
    )


def _rotate_about_top_centre(
    image: Image.Image, rotation: float
) -> tuple[Image.Image, float, float]:
    """Rotate around the block's top-centre and keep that point's coordinates.

    Pillow's ``expand`` rotates around the centre, which would make a rotated
    block drift away from its anchor. This computes the rotated bounds and maps
    the output back to the source with an affine transform instead.
    """
    width, height = image.size
    theta = math.radians(float(rotation))
    cos, sin = math.cos(theta), math.sin(theta)
    # Clockwise-on-screen is negative in Pillow; keep the same sense as rotate().
    corners = [(-width / 2.0, 0.0), (width / 2.0, 0.0), (-width / 2.0, height), (width / 2.0, height)]
    rotated = [
        (cos * x + sin * y, -sin * x + cos * y)
        for x, y in corners
    ]
    min_x = min(point[0] for point in rotated)
    min_y = min(point[1] for point in rotated)
    max_x = max(point[0] for point in rotated)
    max_y = max(point[1] for point in rotated)
    out_w = max(1, int(math.ceil(max_x - min_x)))
    out_h = max(1, int(math.ceil(max_y - min_y)))
    anchor_x = -min_x
    anchor_y = -min_y
    # Inverse map: source = anchor + R(-theta) * (output - anchor_in_output).
    a, b = cos, -sin
    d, e = sin, cos
    c = width / 2.0 - a * anchor_x - b * anchor_y
    f = -d * anchor_x - e * anchor_y
    # Pillow's affine argument maps output coordinates back to the source.
    data = (a, b, c, d, e, f)
    rotated_image = image.transform(
        (out_w, out_h),
        Image.Transform.AFFINE,
        data,
        resample=Image.Resampling.BICUBIC,
    )
    return rotated_image, anchor_x, anchor_y


def text_key(layer, font_stamp: str) -> str:
    """Stable key for one rendered text block; any parameter change invalidates it."""
    payload = {
        "engine": ENGINE_VERSION,
        "font": layer.fontId,
        "stamp": font_stamp,
        "text": layer.text,
        "size": round(float(layer.fontSize), 3),
        "color": layer.color.lower(),
        "vertical": bool(layer.vertical),
        "rotation": round(float(layer.rotation), 3),
        "features": sorted(str(tag) for tag in layer.features),
        "lineHeight": round(float(layer.lineHeight), 4),
        "letterSpacing": round(float(layer.letterSpacing), 4),
        "borders": [[border.color.lower(), round(float(border.width), 3)] for border in layer.borders],
    }
    return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]
