from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from app.comfy import convert_ui_workflow, nearest_bucket, plan_crop
from app.embed_store import EmbedStore, fit_text_layer
from app.models import EmbedBox, EmbedPageDoc, EmbedRasterLayer, EmbedTextLayer, TranslateBubble
from app.translate_store import TranslateStore


def write_page(path: Path, size: tuple[int, int] = (300, 420), color: str = "white") -> None:
    Image.new("RGB", size, color).save(path)


def make_store(tmp_path: Path) -> EmbedStore:
    raw = tmp_path / "raw"
    raw.mkdir(exist_ok=True)
    write_page(raw / "01.png")
    return EmbedStore(tmp_path)


def test_missing_raw_directory_is_reported(tmp_path: Path) -> None:
    with pytest.raises(Exception) as missing:
        EmbedStore(tmp_path)
    assert str(missing.value) == ""


def test_document_round_trip_and_text_bounds_are_recomputed(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.layers = [
        EmbedTextLayer(
            id="text-1",
            name="Line",
            x=20,
            y=30,
            text="你好\n世界",
            fontSize=24,
            color="#FF0000",
        )
    ]

    store.save_document("01", document)
    assert (tmp_path / "embed" / "01.json").is_file()

    reloaded = EmbedStore(tmp_path).load_document("01")
    layer = reloaded.layers[0]
    assert isinstance(layer, EmbedTextLayer)
    assert layer.color == "#ff0000"
    assert layer.w > 1 and layer.h > 1
    info = EmbedStore(tmp_path).info().pages[0]
    assert info.textCount == 1
    assert info.hasDocument


def test_raster_layers_need_pixels_and_must_fit_the_page(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.layers = [
        EmbedRasterLayer(id="patch-1", x=0, y=0, w=50, h=50, image="patch-1.png"),
    ]
    with pytest.raises(ValueError, match="no pixel data"):
        store.save_document("01", document)

    buffer = io.BytesIO()
    Image.new("RGB", (50, 50), "gray").save(buffer, format="PNG")
    name = store.write_patch("01", "patch-1", buffer.getvalue())
    document.layers[0].image = name
    store.save_document("01", document)
    assert EmbedStore(tmp_path).load_document("01").layers[0].image == "patch-1.png"

    document.layers[0].w = 500
    with pytest.raises(ValueError, match="past the page"):
        store.save_document("01", document)


def test_masks_are_written_and_read_back(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "gray").save(buffer, format="PNG")
    image_name = store.write_patch("01", "patch-1", buffer.getvalue())
    layer = EmbedRasterLayer(id="patch-1", x=10, y=10, w=40, h=30, image=image_name)
    document.layers = [layer]
    store.save_document("01", document)

    mask = Image.new("L", (40, 30), 255)
    mask.paste(0, (0, 0, 10, 10))
    mask_buffer = io.BytesIO()
    mask.save(mask_buffer, format="PNG")
    store.write_mask("01", "patch-1", mask_buffer.getvalue())

    document = store.load_document("01")
    document.layers[0].mask = "patch-1.mask.png"
    store.save_document("01", document)

    loaded = EmbedStore(tmp_path).load_document("01").layers[0]
    assert loaded.mask == "patch-1.mask.png"
    restored = EmbedStore(tmp_path).read_layer_mask("01", loaded)
    assert restored is not None
    assert restored.getpixel((5, 5)) == 0
    assert restored.getpixel((20, 20)) == 255


def test_seed_text_layers_skips_untranslated_bubbles(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    translate = TranslateStore(tmp_path)
    document = translate.load_document("01")
    document.bubbles = [
        TranslateBubble.model_validate(
            {
                "id": "b1",
                "box": {"x": 20, "y": 30, "w": 120, "h": 200},
                "order": 0,
                "text": "こんにちは",
                "translation": "你好，世界",
            }
        ),
        TranslateBubble.model_validate(
            {
                "id": "b2",
                "box": {"x": 150, "y": 30, "w": 80, "h": 120},
                "order": 1,
                "text": "本文",
                "translation": "   ",
            }
        ),
    ]
    translate.save_document("01", document)

    created = store.seed_text_layers("01")
    assert len(created) == 1
    layer = created[0]
    assert layer.bubbleId == "b1"
    assert layer.text.replace("\n", "") == "你好，世界"
    assert layer.x >= 20 and layer.y == 30
    assert layer.w <= 120 and layer.h <= 200

    # Second run is idempotent.
    assert store.seed_text_layers("01") == []


def test_fit_text_layer_places_block_inside_the_box() -> None:
    layer = fit_text_layer("这是一段很长的测试文本\n换行", EmbedBox(x=10, y=20, w=160, h=240))
    assert layer.x >= 10
    assert layer.x + layer.w <= 10 + 160
    assert layer.y == 20
    assert layer.h <= 240
    assert layer.fontSize > 0


def test_fit_text_layer_keeps_a_configured_font_size() -> None:
    box = EmbedBox(x=10, y=20, w=160, h=240)
    layer = fit_text_layer("这是一段很长的测试文本" * 4, box, font_size=12)
    assert layer.fontSize == 12
    assert layer.y == 20
    # Wrapping still respects the box height, so the block stays one column wide.
    assert layer.text.replace("\n", "") == "这是一段很长的测试文本" * 4
    assert layer.w > 0 and layer.h <= 240


def test_seed_text_layers_uses_the_configured_font_size(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    translate = TranslateStore(tmp_path)
    document = translate.load_document("01")
    document.bubbles = [
        TranslateBubble.model_validate(
            {
                "id": "b1",
                "box": {"x": 20, "y": 30, "w": 120, "h": 200},
                "order": 0,
                "text": "こんにちは",
                "translation": "你好，世界",
            }
        )
    ]
    translate.save_document("01", document)

    created = store.seed_text_layers("01", font_size=12)
    assert len(created) == 1
    assert created[0].fontSize == 12


def test_config_reads_default_font_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import embed_config

    config_file = tmp_path / "embed.json"
    config_file.write_text('{"text": {"defaultFontSize": 48}}', encoding="utf-8")
    monkeypatch.setattr(embed_config, "CONFIG_PATH", config_file)
    assert embed_config.load_config().text.default_font_size == 48

    config_file.write_text("{}", encoding="utf-8")
    assert embed_config.load_config().text.default_font_size == 12


def test_embed_sync_route_uses_the_configured_font_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import embed_config, main

    store = make_store(tmp_path)
    translate = TranslateStore(tmp_path)
    document = translate.load_document("01")
    document.bubbles = [
        TranslateBubble.model_validate(
            {
                "id": "b1",
                "box": {"x": 20, "y": 30, "w": 120, "h": 200},
                "order": 0,
                "text": "こんにちは",
                "translation": "你好",
            }
        )
    ]
    translate.save_document("01", document)

    monkeypatch.setattr(main, "embed_store", lambda: store)
    monkeypatch.setattr(
        main,
        "load_config",
        lambda: embed_config.EmbedConfig(
            text=embed_config.TextConfig(default_font_size=48.0)
        ),
    )
    assert main.embed_sync("01")["created"] == 1
    assert store.load_document("01").layers[0].fontSize == 48


def test_plan_crop_matches_a_kontext_bucket_and_keeps_the_box() -> None:
    plan = plan_crop((400, 300, 300, 500), 1200, 2000, 0.08)
    bucket_w, bucket_h = nearest_bucket(300, 500)
    assert abs((plan.w / plan.h) - (bucket_w / bucket_h)) < 0.01
    assert plan.x <= 400 and plan.y <= 300
    assert plan.x + plan.w >= 700 and plan.y + plan.h >= 800
    assert (plan.inner_x, plan.inner_y, plan.inner_w, plan.inner_h) == (400 - plan.x, 300 - plan.y, 300, 500)


def test_plan_crop_stays_inside_the_page() -> None:
    plan = plan_crop((0, 0, 300, 400), 300, 400, 0.2)
    assert plan.x == 0 and plan.y == 0
    assert plan.x + plan.w <= 300 and plan.y + plan.h <= 400


def test_ui_workflow_conversion_maps_widgets_and_links() -> None:
    ui = {
        "nodes": [
            {
                "id": 1,
                "type": "LoadImageOutput",
                "inputs": [
                    {"name": "image", "link": None, "widget": {"name": "image"}},
                    {"name": "upload", "link": None, "widget": {"name": "upload"}},
                ],
                "widgets_values": ["pasted.png [output]", {}, "refresh", "image"],
            },
            {
                "id": 2,
                "type": "KSampler",
                "inputs": [
                    {"name": "model", "link": 7},
                    {"name": "seed", "link": None, "widget": {"name": "seed"}},
                    {"name": "steps", "link": None, "widget": {"name": "steps"}},
                ],
                "widgets_values": [42, "randomize", 20],
            },
            {
                "id": 3,
                "type": "SaveImage",
                "inputs": [
                    {"name": "images", "link": 9},
                    {"name": "filename_prefix", "link": None, "widget": {"name": "filename_prefix"}},
                ],
                "widgets_values": ["removed"],
            },
        ],
        "links": [[7, 9, 0, 2, 0, "MODEL"], [9, 2, 0, 3, 0, "IMAGE"]],
    }

    api = convert_ui_workflow(ui)
    assert api["1"]["class_type"] == "LoadImage"
    assert api["1"]["inputs"] == {"image": "pasted.png [output]"}
    assert api["2"]["inputs"] == {"model": ["9", 0], "seed": 42, "steps": 20}
    assert api["3"]["inputs"]["filename_prefix"] == "removed"


def test_text_edits_keep_the_right_edge(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.layers = [EmbedTextLayer(id="t1", x=100, y=10, text="你好", fontSize=20)]
    store.save_document("01", document)

    first = store.load_document("01").layers[0]
    edited = store.load_document("01")
    edited.layers[0].text = "你好\n世界"
    store.save_document("01", edited)
    second = store.load_document("01").layers[0]

    assert second.w > first.w
    assert second.x + second.w == first.x + first.w

    moved = store.load_document("01")
    moved.layers[0].x = 40
    moved.layers[0].text = "你好\n世界\n再次"
    store.save_document("01", moved)
    third = store.load_document("01").layers[0]
    assert third.x == 40
    assert third.w > second.w


def test_document_rejects_duplicate_layer_ids(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = EmbedPageDoc(
        pageId="01",
        sourceFile="01.png",
        layers=[
            EmbedTextLayer(id="same", x=0, y=0, text="A"),
            EmbedTextLayer(id="same", x=0, y=0, text="B"),
        ],
    )
    with pytest.raises(ValueError, match="duplicate layer id"):
        store.save_document("01", document)
