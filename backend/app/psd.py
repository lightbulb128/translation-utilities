"""Minimal PSD writer with real (editable) vertical text layers.

Only what Step 5 emits is supported: 8-bit RGB or grayscale, nested pixel
layers with optional layer masks, and Type layers carrying a ``TySh`` block
plus Photoshop's EngineData so the text stays editable.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

GRAY = 1
RGB = 3

BLEND_NORMAL = b"norm"

TXT2_TEMPLATE = Path(__file__).resolve().parent / "psd_templates" / "txt2_template.bin"


# --------------------------------------------------------------- wire types


def u8(value: int) -> bytes:
    return struct.pack(">B", value & 0xFF)


def i16(value: int) -> bytes:
    return struct.pack(">h", value)


def u16(value: int) -> bytes:
    return struct.pack(">H", value & 0xFFFF)


def i32(value: int) -> bytes:
    return struct.pack(">i", value)


def u32(value: int) -> bytes:
    return struct.pack(">I", value & 0xFFFFFFFF)


def f64(value: float) -> bytes:
    return struct.pack(">d", value)


def unfl(units: bytes, value: float) -> bytes:
    """UnitFloat: 4-byte unit signature + float64."""
    return units + f64(value)


# Photoshop stores 4-character class IDs and keys as a zero length followed by the
# raw signature; these four are the exception and are written as ordinary strings.
RAW_CLASS_NAMES = frozenset({b"warp", b"time", b"hold", b"list", b"json"})


def class_or_key(value: bytes | str) -> bytes:
    data = value.encode("ascii") if isinstance(value, str) else value
    if len(data) == 4 and data not in RAW_CLASS_NAMES:
        return u32(0) + data
    return u32(len(data)) + data


def unicode_string(value: str, *, padded: bool = True) -> bytes:
    data = value.encode("utf-16-be")
    if padded:
        return u32(len(value) + 1) + data + b"\x00\x00"
    return u32(len(value)) + data


def pascal_string(value: str, pad: int = 4) -> bytes:
    data = value.encode("macroman", "replace")[:255]
    out = bytes([len(data)]) + data
    remainder = len(out) % pad
    if remainder:
        out += b"\x00" * (pad - remainder)
    return out


def pad_to(data: bytes, multiple: int) -> bytes:
    remainder = len(data) % multiple
    return data if remainder == 0 else data + b"\x00" * (multiple - remainder)


def packbits(data: bytes) -> bytes:
    out = bytearray()
    index = 0
    length = len(data)
    while index < length:
        run = 1
        while index + run < length and data[index + run] == data[index] and run < 128:
            run += 1
        if run >= 3:
            out.append((257 - run) & 0xFF)
            out.append(data[index])
            index += run
            continue
        start = index
        index += run
        while index < length and index - start < 128:
            if index + 2 < length and data[index] == data[index + 1] == data[index + 2]:
                break
            index += 1
        out.append(index - start - 1)
        out.extend(data[start:index])
    return bytes(out)


# ------------------------------------------------------------- descriptors


@dataclass
class TextInfo:
    text: str
    font_name: str
    font_size_px: float
    color: tuple[int, int, int]
    transform: tuple[float, float, float, float, float, float]
    color_type: int = 1  # 1 = RGB, 0 = grayscale (must match the document mode)
    # Text frame and ink extents, relative to the transform origin.
    frame: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    ink: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    # CoolType font record: Script 3 = Chinese, FontType 1 = TrueType outline.
    font_script: int = 3
    font_type: int = 1
    dpi: float = 72.0


def descriptor(
    class_id: bytes,
    items: list[tuple[bytes, str, object]],
    *,
    with_version: bool = True,
) -> bytes:
    """A descriptor structure.

    Top-level values (``TxLr``, ``warp``) carry the 4-byte version; nested
    ``Objc`` values in Photoshop files do not.
    """
    out = (u32(16) if with_version else b"") + unicode_string("") + class_or_key(class_id)
    out += u32(len(items))
    for key, kind, value in items:
        out += class_or_key(key)
        if kind == "TEXT":
            out += b"TEXT" + unicode_string(str(value))
        elif kind == "enum":
            type_name, enum_value = value  # type: ignore[misc]
            out += b"enum" + class_or_key(type_name) + class_or_key(enum_value)
        elif kind == "long":
            out += b"long" + i32(int(value))  # type: ignore[arg-type]
        elif kind == "doub":
            out += b"doub" + f64(float(value))  # type: ignore[arg-type]
        elif kind == "unfl":
            units, number = value  # type: ignore[misc]
            out += b"UntF" + unfl(units, float(number))
        elif kind == "bool":
            out += b"bool" + u8(1 if value else 0)
        elif kind == "tdta":
            data = bytes(value)  # type: ignore[arg-type]
            out += b"tdta" + u32(len(data)) + data
        elif kind == "objc":
            class_name, child_items = value  # type: ignore[misc]
            out += b"Objc" + descriptor(class_name, child_items, with_version=False)
        else:
            raise ValueError(f"unsupported descriptor type: {kind}")
    return out


FLOAT_KEYS = frozenset({
    "Axis", "XY", "Zone", "WordSpacing", "FirstLineIndent", "GlyphSpacing", "StartIndent",
    "EndIndent", "SpaceBefore", "SpaceAfter", "LetterSpacing", "Values", "GridSize",
    "GridLeading", "PointBase", "BoxBounds", "TransformPoint0", "TransformPoint1",
    "TransformPoint2", "FontSize", "Leading", "HorizontalScale", "VerticalScale",
    "BaselineShift", "Tsume", "OutlineWidth", "AutoLeading",
})
INT_ARRAY_KEYS = frozenset({"RunLengthArray"})


def _engine_number(value: float, *, as_float: bool) -> bytes:
    number = float(value)
    if not as_float and number == int(number):
        return str(int(number)).encode("ascii")
    text = f"{number:.5f}"
    text = re.sub(r"(\d)0+$", r"\1", text)
    text = re.sub(r"^0+\.([1-9])", r".\1", text)
    text = re.sub(r"^-0+\.0(\d)", r"-.0\1", text)
    return text.encode("ascii")


def _engine_value(value: object, level: int, key: str | None = None, in_property: bool = False) -> bytes:
    pad = b"\t" * level
    prefix = b" " if in_property else pad
    if isinstance(value, dict):
        body = b"".join(_engine_property(name, item, level + 1) for name, item in value.items())
        head = b"\n" + pad if in_property else pad
        return head + b"<<\n" + body + pad + b">>"
    if isinstance(value, (list, tuple)):
        numbers = all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
        if numbers:
            as_float = key not in INT_ARRAY_KEYS
            body = b"".join(b" " + _engine_number(item, as_float=as_float) for item in value)  # type: ignore[arg-type]
            return prefix + b"[" + body + b" ]"
        body = b"".join(_engine_value(item, level, key) + b"\n" for item in value)
        return prefix + b"[\n" + body + pad + b"]"
    if isinstance(value, bool):
        return prefix + (b"true" if value else b"false")
    if isinstance(value, str):
        body = bytearray()
        for byte in value.encode("utf-16-be"):
            if byte in (0x28, 0x29, 0x5C):  # ( ) \
                body.append(0x5C)
            body.append(byte)
        return prefix + b"(\xfe\xff" + bytes(body) + b")"
    return prefix + _engine_number(value, as_float=key in FLOAT_KEYS)  # type: ignore[arg-type]


def _engine_property(key: str, value: object, level: int) -> bytes:
    return b"\t" * level + b"/" + key.encode("macroman") + _engine_value(value, level, key, True) + b"\n"


def engine_data(info: TextInfo) -> bytes:
    text = info.text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r")
    if not text.endswith("\r"):
        text += "\r"
    count = len(text)
    color = {"Type": 1, "Values": [1.0, *[channel / 255 for channel in info.color]]}
    if info.color_type == 0:
        gray = (0.299 * info.color[0] + 0.587 * info.color[1] + 0.114 * info.color[2]) / 255
        color = {"Type": 0, "Values": [1.0, round(gray, 5)]}
        stroke = {"Type": 0, "Values": [1.0, 0.0]}
    else:
        stroke = {"Type": 1, "Values": [1, 0, 0, 0]}
    font_size_pt = info.font_size_px
    style = {
        "Font": 0,
        "FontSize": round(font_size_pt, 3),
        "FauxBold": False,
        "FauxItalic": False,
        "AutoLeading": True,
        "Leading": 0,
        "HorizontalScale": 1,
        "VerticalScale": 1,
        "Tracking": 0,
        "AutoKerning": True,
        "Kerning": 0,
        "BaselineShift": 0,
        "FontCaps": 0,
        "FontBaseline": 0,
        "Underline": False,
        "Strikethrough": False,
        "Ligatures": True,
        "DLigatures": False,
        "BaselineDirection": 2,
        "Tsume": 0,
        "StyleRunAlignment": 2,
        "Language": 0,
        "NoBreak": False,
        "FillColor": color,
        "StrokeColor": stroke,
        "YUnderline": 1,
        "HindiNumbers": False,
        "Kashida": 1,
    }
    paragraph_properties = {
        "Justification": 0,
        "FirstLineIndent": 0,
        "StartIndent": 0,
        "EndIndent": 0,
        "SpaceBefore": 0,
        "SpaceAfter": 0,
        "AutoHyphenate": True,
        "HyphenatedWordSize": 6,
        "PreHyphen": 2,
        "PostHyphen": 2,
        "ConsecutiveHyphens": 8,
        "Zone": 36,
        "WordSpacing": [0.8, 1, 1.33],
        "LetterSpacing": [0, 0, 0],
        "GlyphSpacing": [1, 1, 1],
        "AutoLeading": 1.2,
        "LeadingType": 0,
        "Hanging": False,
        "Burasagari": False,
        "KinsokuOrder": 0,
        "EveryLineComposer": False,
    }
    paragraph_sheet = {
        "DefaultStyleSheet": 0,
        "Properties": paragraph_properties,
    }
    run_length = [max(1, count)]
    # Photoshop's document style sheet carries the extra outline flags; the run
    # style above does not. Keep both shapes as Photoshop writes them.
    sheet_name = "Normal Grayscale" if info.color_type == 0 else "Normal RGB"
    sheet_style = dict(style)
    sheet_style.update(
        {
            "FillFlag": True,
            "StrokeFlag": False,
            "FillFirst": True,
            "OutlineWidth": 1.0,
            "CharacterDirection": 0,
            "DiacriticPos": 2,
        }
    )
    resources = {
        "KinsokuSet": [
            {
                "Name": "PhotoshopKinsokuHard",
                "NoStart": "、。，．・：；？！ー―’”）〕］｝〉》」』】ヽヾゝゞ々ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ゛゜?!)]},.:;℃℉¢％‰",
                "NoEnd": "‘“（〔［｛〈《「『【([{￥＄£＠§〒＃",
                "Keep": "―‥",
                "Hanging": "、。.,",
            },
            {
                "Name": "PhotoshopKinsokuSoft",
                "NoStart": "、。，．・：；？！’”）〕］｝〉》」』】ヽヾゝゞ々",
                "NoEnd": "‘“（〔［｛〈《「『【",
                "Keep": "―‥",
                "Hanging": "、。.,",
            },
        ],
        "MojiKumiSet": [
            {"InternalName": "Photoshop6MojiKumiSet1"},
            {"InternalName": "Photoshop6MojiKumiSet2"},
            {"InternalName": "Photoshop6MojiKumiSet3"},
            {"InternalName": "Photoshop6MojiKumiSet4"},
        ],
        "TheNormalStyleSheet": 0,
        "TheNormalParagraphSheet": 0,
        "ParagraphSheetSet": [
            {"Name": sheet_name, "DefaultStyleSheet": 0, "Properties": paragraph_properties}
        ],
        "StyleSheetSet": [{"Name": sheet_name, "StyleSheetData": sheet_style}],
        "FontSet": [
            {
                "Name": info.font_name,
                "Script": info.font_script,
                "FontType": info.font_type,
                "Synthetic": 0,
            }
        ],
        "SuperscriptSize": 0.583,
        "SuperscriptPosition": 0.333,
        "SubscriptSize": 0.583,
        "SubscriptPosition": 0.333,
        "SmallCapSize": 0.7,
    }
    paragraph_lengths: list[int] = []
    start = 0
    for index, char in enumerate(text):
        if char == "\r":
            paragraph_lengths.append(index - start + 1)
            start = index + 1
    if start < len(text):
        paragraph_lengths.append(len(text) - start)
    if not paragraph_lengths:
        paragraph_lengths = [max(1, count)]
    paragraph_runs = [
        {
            "ParagraphSheet": paragraph_sheet,
            "Adjustments": {"Axis": [1, 0, 1], "XY": [0, 0]},
        }
        for _ in paragraph_lengths
    ]

    document = {
        "EngineDict": {
            "Editor": {"Text": text},
            "ParagraphRun": {
                "DefaultRunData": {
                    "ParagraphSheet": {"DefaultStyleSheet": 0, "Properties": {}},
                    "Adjustments": {"Axis": [1, 0, 1], "XY": [0, 0]},
                },
                "RunArray": paragraph_runs,
                "RunLengthArray": paragraph_lengths,
                "IsJoinable": 1,
            },
            "StyleRun": {
                "DefaultRunData": {"StyleSheet": {"StyleSheetData": {}}},
                "RunArray": [{"StyleSheet": {"StyleSheetData": style}}],
                "RunLengthArray": run_length,
                "IsJoinable": 2,
            },
            "GridInfo": {
                "GridIsOn": False,
                "ShowGrid": False,
                "GridSize": 18,
                "GridLeading": 22,
                "GridColor": {"Type": 1, "Values": [1, 0, 0, 1]},
                "GridLeadingFillColor": {"Type": 1, "Values": [1, 0, 0, 1]},
                "AlignLineHeightToGridFlags": False,
            },
            "AntiAlias": 3,
            "UseFractionalGlyphWidths": True,
            "Rendered": {
                "Version": 1,
                "Shapes": {
                    "WritingDirection": 2,
                    "Children": [
                        {
                            "ShapeType": 0,
                            "Procession": 1,
                            "Lines": {"WritingDirection": 2, "Children": []},
                            "Cookie": {
                                "Photoshop": {
                                    "ShapeType": 0,
                                    "PointBase": [0, 0],
                                    "Base": {
                                        "ShapeType": 0,
                                        "TransformPoint0": [1, 0],
                                        "TransformPoint1": [0, 1],
                                        "TransformPoint2": [0, 0],
                                    },
                                }
                            },
                        }
                    ],
                },
            },
        },
        "ResourceDict": resources,
        "DocumentResources": resources,
    }
    return _engine_value(document, 0)


def tysh(info: TextInfo) -> bytes:
    text = info.text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r")
    text_items: list[tuple[bytes, str, object]] = [
        (b"Txt ", "TEXT", text),
        (b"textGridding", "enum", (b"textGridding", b"None")),
        (b"Ornt", "enum", (b"Ornt", b"Vrtc")),
        (b"AntA", "enum", (b"Annt", b"AnSm")),
        (b"TxMg", "enum", (b"TxMg", b"TxNM")),
        (
            b"bounds",
            "objc",
            (
                b"bounds",
                [
                    (b"Left", "unfl", (b"#Pxl", info.frame[0])),
                    (b"Top ", "unfl", (b"#Pxl", info.frame[1])),
                    (b"Rght", "unfl", (b"#Pxl", info.frame[2])),
                    (b"Btom", "unfl", (b"#Pxl", info.frame[3])),
                ],
            ),
        ),
        (
            b"boundingBox",
            "objc",
            (
                b"boundingBox",
                [
                    (b"Left", "unfl", (b"#Pxl", info.ink[0])),
                    (b"Top ", "unfl", (b"#Pxl", info.ink[1])),
                    (b"Rght", "unfl", (b"#Pxl", info.ink[2])),
                    (b"Btom", "unfl", (b"#Pxl", info.ink[3])),
                ],
            ),
        ),
        (b"TextIndex", "long", 0),
        (b"EngineData", "tdta", engine_data(info)),
    ]
    warp_items: list[tuple[bytes, str, object]] = [
        (b"warpStyle", "enum", (b"warpStyle", b"warpNone")),
        (b"warpValue", "doub", 0.0),
        (b"warpPerspective", "doub", 0.0),
        (b"warpPerspectiveOther", "doub", 0.0),
        (b"warpRotate", "enum", (b"Ornt", b"Hrzn")),
    ]
    out = i16(1)
    for value in info.transform:
        out += f64(value)
    out += i16(50) + descriptor(b"TxLr", text_items)
    out += i16(1) + descriptor(b"warp", warp_items)
    # Photoshop writes four float32 zeros here (text box bounds, unused).
    out += struct.pack(">4f", 0.0, 0.0, 0.0, 0.0)
    return out


# ----------------------------------------------------------------- layers


@dataclass
class Layer:
    name: str
    left: int
    top: int
    rgba: np.ndarray
    mask: Optional[np.ndarray] = None
    visible: bool = True
    opacity: int = 255
    text: Optional[TextInfo] = None

    @property
    def width(self) -> int:
        return int(self.rgba.shape[1])

    @property
    def height(self) -> int:
        return int(self.rgba.shape[0])

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height


def _gray(rgba: np.ndarray) -> np.ndarray:
    weights = np.array([0.299, 0.587, 0.114], dtype=np.float32)
    data = rgba[..., :3].astype(np.float32) @ weights
    return np.clip(data + 0.5, 0, 255).astype(np.uint8)


def _planes(layer: Layer, mode: int) -> dict[int, np.ndarray]:
    rgba = layer.rgba
    if rgba.shape[2] == 3:
        rgba = np.dstack([rgba, np.full(rgba.shape[:2], 255, np.uint8)])
    if mode == GRAY:
        return {0: _gray(rgba), -1: rgba[..., 3]}
    return {0: rgba[..., 0], 1: rgba[..., 1], 2: rgba[..., 2], -1: rgba[..., 3]}


def _rle_channel(plane: np.ndarray) -> bytes:
    rows = [packbits(np.ascontiguousarray(plane[index]).tobytes()) for index in range(plane.shape[0])]
    counts = b"".join(u16(len(row)) for row in rows)
    return u16(1) + counts + b"".join(rows)


def _layer_record(layer: Layer, mode: int) -> tuple[bytes, list[bytes]]:
    planes = _planes(layer, mode)
    if layer.mask is not None:
        planes[-2] = layer.mask

    channel_ids = [-1] + [key for key in sorted(planes) if key >= 0]
    if layer.mask is not None:
        channel_ids.append(-2)

    encoded = {key: _rle_channel(planes[key]) for key in channel_ids}
    record = i32(layer.top) + i32(layer.left) + i32(layer.bottom) + i32(layer.right)
    record += u16(len(channel_ids))
    for key in channel_ids:
        record += i16(key) + u32(len(encoded[key]))

    record += b"8BIM" + BLEND_NORMAL + u8(layer.opacity) + u8(0)
    flags = 0x08
    if not layer.visible:
        flags |= 0x02
    record += u8(flags) + u8(0)

    extra = b""
    if layer.mask is not None:
        extra += u32(20)
        extra += i32(layer.top) + i32(layer.left) + i32(layer.bottom) + i32(layer.right)
        extra += u8(0) + u8(0) + b"\x00\x00"
    else:
        extra += u32(0)
    extra += u32(0)  # layer blending ranges
    extra += pascal_string(layer.name or "Layer", 4)

    if layer.text is not None:
        extra += _block(b"TySh", tysh(layer.text))
    extra += _block(b"luni", unicode_string(layer.name or "Layer", padded=False), 4)
    if layer.text is not None:
        extra += _block(b"lnsr", b"luni")
    identifier = zlib.crc32(f"{layer.name}:{layer.left}:{layer.top}".encode("utf-8")) & 0x7FFFFFFF
    extra += _block(b"lyid", u32(identifier))
    extra = pad_to(extra, 2)

    record += u32(len(extra)) + extra
    return record, [encoded[key] for key in channel_ids]


def _block(key: bytes, data: bytes, round_to: int = 2) -> bytes:
    padded = pad_to(data, round_to)
    return b"8BIM" + key + u32(len(padded)) + padded


def _gray_info(info: TextInfo) -> TextInfo:
    value = int(round(0.299 * info.color[0] + 0.587 * info.color[1] + 0.114 * info.color[2]))
    return TextInfo(
        text=info.text,
        font_name=info.font_name,
        font_size_px=info.font_size_px,
        color=(value, value, value),
        transform=info.transform,
        color_type=0,
        frame=info.frame,
        ink=info.ink,
        dpi=info.dpi,
    )


def build_psd(
    *,
    width: int,
    height: int,
    mode: int,
    dpi: float | None,
    layers: list[Layer],
    composite: np.ndarray,
    txt2: bytes | None = None,
) -> bytes:
    """Serialize a PSD. ``layers`` are ordered bottom to top."""
    if mode not in (GRAY, RGB):
        raise ValueError("only 8-bit grayscale and RGB are supported")
    channels = 1 if mode == GRAY else 3
    depth = 8
    color_mode = GRAY if mode == GRAY else RGB

    header = b"8BPS" + u16(1) + b"\x00" * 6 + u16(channels) + u32(height) + u32(width) + u16(depth) + u16(color_mode)

    color_mode_data = u32(0)
    image_resources = _image_resources(dpi)

    records = b""
    channel_data = b""
    for layer in layers:
        if layer.text is not None and mode == GRAY:
            layer.text = _gray_info(layer.text)
        record, encoded = _layer_record(layer, mode)
        records += record
        channel_data += b"".join(encoded)

    layer_info = i16(len(layers)) + records + channel_data
    layer_info = pad_to(layer_info, 4)
    layer_and_mask = u32(len(layer_info)) + layer_info + u32(0)  # empty global mask info
    if txt2:
        layer_and_mask += b"8BIM" + b"Txt2" + u32(len(txt2)) + pad_to(txt2, 4)

    if mode == GRAY:
        planes = [composite if composite.ndim == 2 else _gray(np.dstack([composite] * 3))]
    else:
        planes = [composite[..., 0], composite[..., 1], composite[..., 2]]
    rows = [packbits(np.ascontiguousarray(plane[index]).tobytes()) for plane in planes for index in range(height)]
    composite_data = u16(1) + b"".join(u16(len(row)) for row in rows) + b"".join(rows)

    return (
        header
        + color_mode_data
        + u32(len(image_resources))
        + image_resources
        + u32(len(layer_and_mask))
        + layer_and_mask
        + composite_data
    )


def _image_resources(dpi: float | None) -> bytes:
    if not dpi or dpi <= 0:
        return b""
    fixed = int(round(dpi * 65536))
    data = struct.pack(">ihhihh", fixed, 1, 1, fixed, 1, 1)
    block = b"8BIM" + u16(0x03ED) + b"\x00\x00" + u32(len(data)) + data
    return pad_to(block, 2)


def txt2_block(font_name: str) -> bytes:
    """Document-level TEXT_ENGINE_DATA (optional).

    Photoshop only writes this block for documents that contain type layers; it
    holds the document's text resources and one frame per text layer. It is a
    cache that Photoshop rebuilds on open — writers such as ``ag-psd`` omit it
    for freshly created text and Photoshop keeps the layers editable — so export
    leaves it out by default (``text.includeTextEngine``).

    The template is a Photoshop-written payload whose text frame list has been
    emptied; the first font entry is renamed to the configured PostScript name.
    The payload is a bare ``/key value`` sequence — Photoshop does *not* wrap it
    in ``<< >>``, and a malformed payload makes the whole file fail to open.
    """
    try:
        template = TXT2_TEMPLATE.read_bytes()
    except OSError:
        return b""
    return _patch_first_font(template, font_name)


def _patch_first_font(resources: bytes, font_name: str) -> bytes:
    marker = b"(\xfe\xff"
    start = resources.find(marker)
    if start < 0 or not font_name:
        return resources
    index = start + len(marker)
    end = index
    while end < len(resources):
        char = resources[end]
        if char == 0x5C:  # escaped byte
            end += 2
            continue
        if char == 0x29:  # ')'
            break
        end += 1
    return resources[:start] + marker + font_name.encode("utf-16-be") + resources[end:]
