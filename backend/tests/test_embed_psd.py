from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app import embed_text, psd

psd_tools = pytest.importorskip("psd_tools")


def font_path() -> Path:
    candidate = Path("C:/Windows/Fonts/msyh.ttc")
    if candidate.is_file():
        return candidate
    pytest.skip("no CJK font available")


def build_sample() -> bytes:
    width, height = 240, 320
    base = Image.linear_gradient("L").resize((width, height)).convert("RGB")
    patch = Image.new("RGBA", (80, 100), (255, 0, 0, 255))
    mask = np.full((100, 80), 255, np.uint8)
    mask[:30, :30] = 0

    text_png, metrics = embed_text.render_text_png(
        text="你好\n世界",
        font_size=40,
        line_height=1.05,
        column_gap=0.15,
        color="#000000",
        font_path=font_path(),
    )
    text_image = Image.open(io.BytesIO(text_png))
    col_width = metrics.col_width
    origin_x = 100 + metrics.width - col_width / 2
    info = psd.TextInfo(
        text="你好\n世界",
        font_name="MicrosoftYaHei",
        font_size_px=40,
        color=(0, 0, 0),
        transform=(1.0, 0.0, 0.0, 1.0, origin_x, 40.0),
        dpi=300.0,
        frame=(-(metrics.width - col_width / 2), 0.0, col_width / 2, metrics.height),
        ink=(-(metrics.width - col_width / 2), 0.0, col_width / 2, metrics.height),
    )
    layers = [
        psd.Layer(name="Background", left=0, top=0, rgba=np.asarray(base.convert("RGBA"))),
        psd.Layer(name="Patch 1", left=60, top=220, rgba=np.asarray(patch), mask=mask),
        psd.Layer(
            name="text-1",
            left=100,
            top=40,
            rgba=np.asarray(text_image.convert("RGBA")),
            text=info,
        ),
    ]
    composite = base.copy()
    composite.paste(patch, (60, 220), Image.fromarray(mask))
    composite.paste(text_image, (100, 40), text_image.split()[-1])
    return psd.build_psd(
        width=width,
        height=height,
        mode=psd.RGB,
        dpi=300,
        layers=layers,
        composite=np.asarray(composite),
        txt2=psd.txt2_block("MicrosoftYaHei"),
    )


def test_psd_round_trip_keeps_layers_masks_and_text(tmp_path: Path) -> None:
    target = tmp_path / "page.psd"
    target.write_bytes(build_sample())

    opened = psd_tools.PSDImage.open(target)
    assert opened.size == (240, 320)
    assert opened.depth == 8

    names = [layer.name for layer in opened]
    assert names == ["Background", "Patch 1", "text-1"]

    patch = opened[1]
    assert patch.kind == "pixel"
    assert patch.bbox == (60, 220, 140, 320)
    assert patch.mask is not None
    assert patch.mask.bbox == (60, 220, 140, 320)

    text = opened[2]
    assert text.kind == "type"
    assert text.text == "你好\r世界"
    assert text.transform[:4] == (1.0, 0.0, 0.0, 1.0)
    assert text.resource_dict["FontSet"][0]["Name"] == "MicrosoftYaHei"

    # Photoshop-facing fields: font size stays in document pixels, and the
    # descriptor carries the frame/ink boxes plus the text-manager enum.
    block = text._record.tagged_blocks.get(psd_tools.psd.tagged_blocks.Tag.TYPE_TOOL_OBJECT_SETTING)
    data = block.data
    assert set(data.text_data.keys()) >= {b"Txt ", b"Ornt", b"AntA", b"TxMg", b"bounds", b"boundingBox"}
    assert data.text_data[b"Ornt"].enum == b"Vrtc"
    assert data.text_data[b"TxMg"].enum == b"TxNM"
    bounds = data.text_data[b"bounds"]
    assert bounds[b"Left"] < 0 < bounds[b"Rght"]
    style = data.text_data[b"EngineData"].value["EngineDict"]["StyleRun"]["RunArray"][0]["StyleSheet"][
        "StyleSheetData"
    ]
    assert style["FontSize"] == pytest.approx(40.0)

    # The trailing text-box values must be four float32 zeros, like Photoshop.
    tail = block.tobytes()[-16:]
    assert tail == b"\x00" * 16


def test_psd_carries_document_text_engine_data(tmp_path: Path) -> None:
    target = tmp_path / "page.psd"
    target.write_bytes(build_sample())
    opened = psd_tools.PSDImage.open(target)
    blocks = opened._record.layer_and_mask_information.tagged_blocks
    block = blocks.get(psd_tools.psd.tagged_blocks.Tag.TEXT_ENGINE_DATA)
    assert block is not None
    resources = block.data["0"]
    assert resources["1"]["0"][0]["0"]["0"]["0"] == "MicrosoftYaHei"
    # The text frame list is empty; the rest of the engine dict is intact.
    assert len(block.data["1"]["1"]) == 0
    assert len(block.data["1"]["0"]) > 0


def test_psd_composite_reflects_the_layer_mask_and_text(tmp_path: Path) -> None:
    target = tmp_path / "page.psd"
    target.write_bytes(build_sample())
    opened = psd_tools.PSDImage.open(target)
    rendered = np.asarray(opened.composite().convert("RGB"))

    # Erased corner shows the background gradient, not the red patch.
    assert rendered[222, 62][0] < 250
    assert rendered[222, 62][0] == rendered[222, 62][1]
    # The kept part of the patch stays red.
    assert rendered[300, 130][0] > 240
    assert rendered[300, 130][1] < 20
    # Text pixels are dark.
    text_region = rendered[40:124, 100:200]
    assert int(text_region.min()) < 60


def test_grayscale_psd_desaturates_text(tmp_path: Path) -> None:
    width, height = 120, 160
    base = Image.new("L", (width, height), 255)
    text_png, metrics = embed_text.render_text_png(
        text="红",
        font_size=60,
        line_height=1.0,
        column_gap=0.1,
        color="#ff0000",
        font_path=font_path(),
    )
    text_image = Image.open(io.BytesIO(text_png))
    info = psd.TextInfo(
        text="红",
        font_name="MicrosoftYaHei",
        font_size_px=60,
        color=(255, 0, 0),
        transform=(1.0, 0.0, 0.0, 1.0, 10.0 + metrics.width, 10.0),
        dpi=72.0,
    )
    composite = base.copy()
    composite.paste(text_image.convert("L"), (10, 10), text_image.split()[-1])
    payload = psd.build_psd(
        width=width,
        height=height,
        mode=psd.GRAY,
        dpi=72,
        layers=[
            psd.Layer(name="Background", left=0, top=0, rgba=np.asarray(base.convert("RGBA"))),
            psd.Layer(
                name="text-1",
                left=10,
                top=10,
                rgba=np.asarray(text_image.convert("RGBA")),
                text=info,
            ),
        ],
        composite=np.asarray(composite),
    )
    target = tmp_path / "gray.psd"
    target.write_bytes(payload)
    opened = psd_tools.PSDImage.open(target)
    assert opened.channels == 1
    assert opened.color_mode.name == "GRAYSCALE"
    block = opened[1]._record.tagged_blocks.get(psd_tools.psd.tagged_blocks.Tag.TYPE_TOOL_OBJECT_SETTING)
    style = block.data.text_data[b"EngineData"].value["EngineDict"]["StyleRun"]["RunArray"][0][
        "StyleSheet"
    ]["StyleSheetData"]
    # Grayscale documents must carry a Type 0 fill colour, like Photoshop.
    assert style["FillColor"]["Type"] == 0
    assert len(style["FillColor"]["Values"]) == 2


def test_engine_data_escapes_reserved_characters_once() -> None:
    info = psd.TextInfo(
        text="你好",
        font_name="MicrosoftYaHei",
        font_size_px=40,
        color=(0, 0, 0),
        transform=(1.0, 0.0, 0.0, 1.0, 10.0, 10.0),
    )
    raw = psd.engine_data(info)
    # ``(``, ``)`` and ``\`` are escaped byte-wise; escaping twice would corrupt
    # the kinsoku strings and make Photoshop reject the type data.
    assert b"\\\\)" not in raw
    parsed = psd_tools.psd.engine_data.EngineData.frombytes(raw)
    no_start = parsed["DocumentResources"]["KinsokuSet"][0]["NoStart"].value
    assert "?!)]},.:;℃℉¢％‰" in no_start
    assert parsed["DocumentResources"]["KinsokuSet"][0]["NoEnd"].value == "‘“（〔［｛〈《「『【([{￥＄£＠§〒＃"
    assert parsed["EngineDict"]["Editor"]["Text"].value == "你好" + chr(13)


def test_type_descriptor_uses_photoshop_class_encodings() -> None:
    info = psd.TextInfo(
        text="你好",
        font_name="MicrosoftYaHei",
        font_size_px=40,
        color=(0, 0, 0),
        transform=(1.0, 0.0, 0.0, 1.0, 10.0, 10.0),
    )
    blob = psd.tysh(info)
    # Photoshop writes 4-character class IDs as a zero length plus the raw
    # signature, except for 'warp' which stays a length-prefixed string.
    assert b"\x00\x00\x00\x00TxLr" in blob
    assert b"\x00\x00\x00\x04warp" in blob
    assert b"\x00\x00\x00\x04TxLr" not in blob


def test_packbits_round_trip() -> None:
    data = bytes([0] * 300 + [1, 2, 3] * 40 + [7] + [9] * 200)
    packed = psd.packbits(data)
    # Minimal decoder for verification.
    out = bytearray()
    index = 0
    while index < len(packed):
        header = packed[index]
        index += 1
        if header < 128:
            count = header + 1
            out.extend(packed[index : index + count])
            index += count
        elif header > 128:
            count = 257 - header
            out.extend([packed[index]] * count)
            index += 1
    assert bytes(out) == data
