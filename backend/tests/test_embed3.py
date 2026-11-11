from __future__ import annotations

import json
import re
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main
from app.embed3 import labelplus as embed3_labelplus
from app.embed3 import raster, render
from app.embed3 import text as text_engine
from app.embed3.fonts import registry
from app.embed3.store import Embed3Store, EmptyRawDirectoryError, new_text_id
from app.models import (
    Embed3FillOp,
    Embed3ImportRequest,
    Embed3SelectionOp,
    Embed3TextLayer,
)
from app.workspace import Workspace


def bubble_page(path: Path, size: tuple[int, int] = (240, 240)) -> None:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 40, 200, 200), outline="black", width=3)
    draw.line((90, 90, 150, 150), fill="black", width=4)
    draw.line((150, 90, 90, 150), fill="black", width=4)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def make_store(tmp_path: Path) -> Embed3Store:
    bubble_page(tmp_path / "raw" / "01.png")
    return Embed3Store(tmp_path)


def font_id_or_skip() -> str:
    font = registry.default_font()
    if font is None:
        pytest.skip("no fonts under .fonts/")
    return font.id


def write_translation(root: Path, translation: str = "你好\n世界") -> None:
    root.joinpath("translate").mkdir(exist_ok=True)
    payload = {
        "version": 1,
        "pageId": "01",
        "sourceFile": "01.png",
        "bubbles": [
            {
                "id": "b1",
                "box": {"x": 60, "y": 50, "w": 120, "h": 140},
                "kind": "inside_bubble",
                "order": 0,
                "text": "テスト",
                "translation": translation,
            }
        ],
    }
    (root / "translate" / "01.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_missing_raw_is_reported(tmp_path: Path) -> None:
    with pytest.raises(EmptyRawDirectoryError):
        Embed3Store(tmp_path)


def test_bubble_selection_fills_holes_but_keeps_the_outline(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    pixels = raster.source_rgb(store.base_image("01"))
    selection = [Embed3SelectionOp(kind="bubble", x=120, y=70, tolerance=40)]
    mask = raster.selection_mask(pixels, selection)

    assert mask[70, 120]
    assert mask[120, 120]  # the hole between the X strokes is included
    assert not mask[120, 40]  # the bubble outline stays outside the selection

    document = store.load_document("01")
    document.selection = selection
    document.fills = [Embed3FillOp(id="fill-1", color="#ffffff", selection=selection)]
    store.save_document("01", document)

    filled = np.asarray(store.apply_fills("01"))
    assert tuple(filled[120, 120]) == (255, 255, 255)  # old lettering removed
    assert tuple(filled[120, 40]) == (0, 0, 0)  # outline kept


def test_selection_unions_rectangles_and_can_subtract(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    pixels = raster.source_rgb(store.base_image("01"))
    union = raster.selection_mask(
        pixels,
        [
            Embed3SelectionOp(kind="rect", x=0, y=0, w=50, h=50),
            Embed3SelectionOp(kind="rect", x=60, y=0, w=20, h=20),
        ],
    )
    assert union[10, 10] and union[10, 65]
    assert not union[100, 100]

    subtracted = raster.selection_mask(
        pixels,
        [
            Embed3SelectionOp(kind="rect", x=0, y=0, w=50, h=50),
            Embed3SelectionOp(kind="rect", x=10, y=10, w=10, h=10, subtract=True),
        ],
    )
    assert subtracted[5, 5]
    assert not subtracted[15, 15]


def test_import_centres_rendered_ink_and_keeps_explicit_line_breaks(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    request = Embed3ImportRequest(fontId=font_id_or_skip())
    created, updated, document = store.import_texts("01", request)

    assert len(created) == 1
    assert updated == []
    layer = document.texts[0]
    assert abs(layer.anchorX - layer.anchorOffsetX + layer.w / 2 - 120) <= 1
    assert abs(layer.y - layer.anchorOffsetY + layer.h / 2 - 120) <= 1
    assert layer.text == "你好\n世界"
    assert layer.renderedKey
    assert not layer.needRender
    assert store.text_cache_path(layer.renderedKey).is_file()
    assert layer.w > 1 and layer.h > 1
    assert 4 <= layer.fontSize < 120

    reloaded = Embed3Store(tmp_path).load_document("01")
    assert reloaded.texts[0].renderedKey == layer.renderedKey
    assert not reloaded.texts[0].needRender


def test_reimport_skips_existing_layers_unless_relayout_is_requested(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    request = Embed3ImportRequest(fontId=font_id_or_skip())
    created, _updated, document = store.import_texts("01", request)
    layer = document.texts[0]
    layer.anchorX = 77
    store.save_document("01", document)

    write_translation(tmp_path, "新しい\n台詞")
    skipped, skipped_updated, _document = store.import_texts("01", request)
    assert skipped == [] and skipped_updated == []
    assert _document.texts[0].anchorX == 77

    updated_request = Embed3ImportRequest(fontId=request.fontId, overwrite=True)
    created_again, updated, document_again = store.import_texts("01", updated_request)
    assert created_again == []
    assert updated == created
    assert document_again.texts[0].text == "新しい\n台詞"
    assert 4 <= document_again.texts[0].fontSize < 120
    assert document_again.texts[0].fontId == request.fontId
    assert document_again.texts[0].anchorX != 77


def test_rotation_keeps_the_top_centre_anchor() -> None:
    marker = Image.new("RGBA", (100, 40), (0, 0, 0, 0))
    marker.putpixel((49, 0), (255, 0, 0, 255))
    rotated, anchor_x, anchor_y = text_engine._rotate_about_top_centre(marker, 20)

    pixels = rotated.load()
    red: list[tuple[int, int]] = []
    for y in range(rotated.height):
        for x in range(rotated.width):
            r, g, _b, a = pixels[x, y]
            if a > 10 and r > 200 and g < 60:
                red.append((x, y))
    assert red
    distance = min(abs(x - anchor_x) + abs(y - anchor_y) for x, y in red)
    assert distance <= 2.5
    assert 0 <= anchor_x <= rotated.width and 0 <= anchor_y <= rotated.height


def test_horizontal_rotation_and_border_rings_change_the_block(tmp_path: Path) -> None:
    face = registry.face(font_id_or_skip())
    sample = "你好世界\n再见"
    plain = text_engine.render(face, sample, size=48, vertical=True)
    horizontal = text_engine.render(face, sample, size=48, vertical=False)
    rotated = text_engine.render(face, sample, size=48, vertical=True, rotation=20)
    ringed = text_engine.render(
        face,
        sample,
        size=48,
        vertical=True,
        borders=[("#ffffff", 8), ("#000000", 3)],
    )

    assert plain.columns == 2
    assert horizontal.columns == 2
    assert (plain.width, plain.height) != (horizontal.width, horizontal.height)
    assert (rotated.width, rotated.height) != (plain.width, plain.height)
    assert ringed.width >= plain.width and ringed.height >= plain.height
    assert ringed.image.size == (ringed.width, ringed.height)


def test_editing_text_marks_it_for_render_and_render_updates_the_cache(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    request = Embed3ImportRequest(fontId=font_id_or_skip())
    _created, _updated, document = store.import_texts("01", request)
    layer = document.texts[0]
    first_key = layer.renderedKey

    layer.text = layer.text + "\n追加"
    store.save_document("01", document)
    assert store.load_document("01").texts[0].needRender

    document, rendered = store.render_text("01", layer.id)
    assert rendered.renderedKey != first_key
    assert not rendered.needRender
    assert store.text_cache_path(rendered.renderedKey).is_file()
    assert not store.load_document("01").texts[0].needRender


def test_text_key_tracks_style_changes() -> None:
    layer = Embed3TextLayer(
        id=new_text_id(),
        anchorX=10,
        y=20,
        text="abc",
        fontId="f1",
        fontSize=24,
        features=["liga"],
    )
    base = text_engine.text_key(layer, "1-1")
    layer.fontSize = 25
    assert text_engine.text_key(layer, "1-1") != base
    layer.fontSize = 24
    layer.features = ["dlig"]
    assert text_engine.text_key(layer, "1-1") != base


def test_export_writes_a_grayscale_png_with_text(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    request = Embed3ImportRequest(fontId=font_id_or_skip())
    _created, _updated, document = store.import_texts("01", request)
    document.texts[0].accepted = True
    document.fills = [
        Embed3FillOp(
            id="fill-1",
            color="#ffffff",
            selection=[Embed3SelectionOp(kind="bubble", x=120, y=70, tolerance=40)],
        )
    ]
    store.save_document("01", document)

    result = render.export_page(store, "01")
    target = tmp_path / "embed-v3" / "01.png"
    assert target.is_file()
    assert result["mode"] == "gray"
    with Image.open(target) as image:
        assert image.size == (240, 240)
        assert image.mode == "L"
        assert image.getpixel((120, 120)) == 255
        visible_dark = int((np.asarray(image)[50:190, 60:180] < 128).sum())

    document.texts[0].visible = False
    store.save_document("01", document)
    render.export_page(store, "01")
    with Image.open(target) as image:
        hidden_dark = int((np.asarray(image)[50:190, 60:180] < 128).sum())
    assert visible_dark > hidden_dark


def test_raster_opacity_blends_fills_back_toward_the_source(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.fills = [
        Embed3FillOp(
            id="fill-1",
            color="#000000",
            selection=[Embed3SelectionOp(kind="rect", x=60, y=60, w=20, h=20)],
        )
    ]
    store.save_document("01", document)

    opaque = np.asarray(store.apply_fills("01"))
    assert tuple(opaque[70, 70]) == (0, 0, 0)

    document.rasterOpacity = 0.5
    store.save_document("01", document)
    blended = np.asarray(store.apply_fills("01"))
    assert 100 <= int(blended[70, 70, 0]) <= 155
    assert tuple(blended[10, 10]) == tuple(np.asarray(store.base_image("01"))[10, 10])

    document.rasterOpacity = 0.0
    store.save_document("01", document)
    restored = np.asarray(store.apply_fills("01"))
    assert tuple(restored[70, 70]) == tuple(np.asarray(store.base_image("01"))[70, 70])


def test_export_honours_raster_and_text_opacity(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    request = Embed3ImportRequest(fontId=font_id_or_skip())
    _created, _updated, document = store.import_texts("01", request)
    document.texts[0].accepted = True
    document.fills = [
        Embed3FillOp(
            id="fill-1",
            color="#000000",
            selection=[Embed3SelectionOp(kind="rect", x=200, y=200, w=20, h=20)],
        )
    ]
    store.save_document("01", document)

    render.export_page(store, "01")
    with Image.open(tmp_path / "embed-v3" / "01.png") as image:
        solid = np.asarray(image)
    assert int(solid[210, 210]) == 0
    solid_ink = int((solid[50:267, 59:181] < 128).sum())

    document = store.load_document("01")
    document.rasterOpacity = 0.5
    document.texts[0].opacity = 0.5
    store.save_document("01", document)
    render.export_page(store, "01")
    with Image.open(tmp_path / "embed-v3" / "01.png") as image:
        faded = np.asarray(image)
    assert 100 <= int(faded[210, 210]) <= 155
    assert int((faded[50:267, 59:181] < 128).sum()) < solid_ink


def test_export_bakes_only_accepted_text_and_labelplus_carries_the_rest(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    _created, _updated, document = store.import_texts("01", Embed3ImportRequest(fontId=font_id_or_skip()))
    render.export_page(store, "01")
    with Image.open(tmp_path / "embed-v3" / "01.png") as image:
        unaccepted_ink = int((np.asarray(image) < 128).sum())

    document = store.load_document("01")
    document.texts[0].accepted = True
    store.save_document("01", document)
    render.export_page(store, "01")
    with Image.open(tmp_path / "embed-v3" / "01.png") as image:
        accepted_ink = int((np.asarray(image) < 128).sum())
    assert accepted_ink > unaccepted_ink

    assert embed3_labelplus.export(store, overwrite=True)["labels"] == 0

    document.texts[0].accepted = False
    store.save_document("01", document)
    stats = embed3_labelplus.export(store, overwrite=True)
    assert stats == {"pages": 1, "labels": 1, "accepted": 0, "path": stats["path"]}
    raw = (tmp_path / "embed-v3" / "labelplus.txt").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    content = raw.decode("utf-8-sig").replace("\r\n", "\n")
    assert ">>>>>>>>[01.png]<<<<<<<<" in content
    assert "你好\n世界" in content
    assert re.search(r"----------------\[1\]----------------\[\d\.\d{3},\d\.\d{3},1\]", content)

    # Accepting alone is enough to keep it out of the LabelPlus file.
    document.texts[0].accepted = True
    store.save_document("01", document)
    assert embed3_labelplus.export(store, overwrite=True)["labels"] == 0
    with pytest.raises(FileExistsError):
        embed3_labelplus.export(store)


def test_api_selection_fill_render_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    write_translation(tmp_path)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    client = TestClient(main.app)

    pages = client.get("/api/embed3/pages")
    assert pages.status_code == 200
    assert pages.json()["pages"][0]["translatedCount"] == 1

    selection = {
        "selection": [
            {"kind": "bubble", "x": 120, "y": 70, "w": 1, "h": 1, "tolerance": 40, "grow": 0, "subtract": False}
        ]
    }
    preview = client.post("/api/embed3/pages/01/selection?size=hi", json=selection)
    assert preview.status_code == 200
    assert preview.json()["coverage"] > 10
    assert client.get(preview.json()["url"]).status_code == 200

    filled = client.post("/api/embed3/pages/01/fill", json={"color": "#ffffff", "selection": selection["selection"]})
    assert filled.status_code == 200
    assert len(filled.json()["fills"]) == 1
    assert client.get("/api/embed3/pages/01/preview?size=mid").status_code == 200

    document = filled.json()
    document["rasterOpacity"] = 0.4
    saved = client.put("/api/embed3/pages/01", json=document)
    assert saved.status_code == 200
    assert saved.json()["rasterOpacity"] == 0.4
    assert client.get("/api/embed3/pages/01").json()["rasterOpacity"] == 0.4
    document = saved.json()

    font_id = font_id_or_skip()
    imported = client.post(
        "/api/embed3/pages/01/import-texts",
        json={"fontId": font_id, "fontSize": 24, "overwrite": False},
    )
    assert imported.status_code == 200
    layer = imported.json()["document"]["texts"][0]
    assert abs(layer["anchorX"] - layer["anchorOffsetX"] + layer["w"] / 2 - 120) <= 1
    assert 4 <= layer["fontSize"] < 120
    assert client.get(f"/api/embed3/pages/01/texts/{layer['id']}.png").status_code == 200

    started = client.post("/api/embed3/export", json={"pageIds": ["01"], "overwrite": True})
    assert started.status_code == 200
    job_id = started.json()["id"]
    for _ in range(80):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.05)
    assert job["status"] == "done", job
    assert (tmp_path / "embed-v3" / "01.png").is_file()


def _full_page_bubble_mask(pixels: np.ndarray, op: Embed3SelectionOp) -> np.ndarray:
    """Straightforward implementation: flood fill, then work on the whole page."""
    height, width = pixels.shape[:2]
    tolerance = int(min(255, max(0, op.tolerance)))
    mask = np.zeros((height + 2, width + 2), np.uint8)
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8)
    cv2.floodFill(
        pixels.copy(),
        mask,
        (int(op.x), int(op.y)),
        (0, 0, 0),
        (tolerance, tolerance, tolerance),
        (tolerance, tolerance, tolerance),
        flags,
    )
    selected = mask[1:-1, 1:-1] > 0
    if not selected.any():
        return selected
    inverse = (~selected).astype(np.uint8)
    padded = np.pad(inverse, 1, constant_values=1)
    _count, labels = cv2.connectedComponents(padded, connectivity=4)
    exterior = labels[0, 0]
    holes = (labels[1:-1, 1:-1] != exterior) & (inverse == 1)
    selected = selected | holes
    if op.grow:
        kernel = np.ones((op.grow * 2 + 1, op.grow * 2 + 1), np.uint8)
        selected = cv2.dilate(selected.astype(np.uint8), kernel, iterations=1) > 0
    return selected


@pytest.mark.parametrize(
    "op",
    [
        Embed3SelectionOp(kind="bubble", x=120, y=70, tolerance=40),
        Embed3SelectionOp(kind="bubble", x=120, y=70, tolerance=40, grow=4),
        Embed3SelectionOp(kind="bubble", x=0, y=0, tolerance=12, grow=3),
        Embed3SelectionOp(kind="bubble", x=239, y=239, tolerance=200, grow=1),
    ],
)
def test_bubble_mask_matches_a_full_page_computation(
    tmp_path: Path, op: Embed3SelectionOp
) -> None:
    store = make_store(tmp_path)
    pixels = raster.source_rgb(store.base_image("01"))
    np.testing.assert_array_equal(
        raster.bubble_mask(pixels, op), _full_page_bubble_mask(pixels, op)
    )


def test_selection_mask_reuses_the_previous_prefix(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    first = [Embed3SelectionOp(kind="bubble", x=120, y=70, tolerance=40)]
    second = first + [Embed3SelectionOp(kind="rect", x=10, y=10, w=30, h=30)]
    third = second + [Embed3SelectionOp(kind="rect", x=15, y=15, w=10, h=10, subtract=True)]
    pixels = store.composite_array("01", document)

    for selection in (first, second, third):
        np.testing.assert_array_equal(
            raster.selection_mask(pixels, selection), store.selection_mask("01", document, selection)
        )
