from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import cv2
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main
from app.embed3 import render, smart
from app.embed3.fonts import registry
from app.embed3.store import Embed3Store
from app.models import Embed3ImportRequest, TranslateBubble
from app.translate import clear_detection, detect_page_layout
from app.translate_store import TranslateStore
from app.vision.base import LayoutRegion, LayoutResult
from app.workspace import Workspace


def font_id() -> str:
    font = registry.default_font()
    if font is None:
        pytest.skip("no fonts under .fonts/")
    return font.id


def fixture_page(root: Path, *, inverse: bool = False) -> Embed3Store:
    (root / "raw").mkdir()
    paper, ink = ("black", "white") if inverse else ("white", "black")
    image = Image.new("RGB", (320, 480), paper)
    draw = ImageDraw.Draw(image)
    draw.ellipse((35, 35, 285, 445), outline=ink, width=3)
    for x in (132, 180):
        for y in range(130, 323, 28):
            draw.rectangle((x, y, x + 15, y + 19), fill=ink)
            draw.rectangle((x + 4, y + 4, x + 11, y + 15), fill=paper)
    image.save(root / "raw" / "01.png")
    text = np.zeros((240, 160), bool)
    text[65:159, 66:98] = True
    balloon = Image.new("1", (160, 240))
    ImageDraw.Draw(balloon).ellipse((20, 20, 140, 220), fill=1)

    class Detector:
        id = "test-instances"

        def detect(self, image: Image.Image) -> LayoutResult:
            return LayoutResult(regions=[
                LayoutRegion(132, 130, 64, 188, kind="inside_bubble",
                             score=0.95, text_mask=text, bubble_mask=np.asarray(balloon)),
            ])

    translations = TranslateStore(root)
    detect_page_layout(translations, translations.page("01"), Detector())
    document = translations.load_document("01")
    document.bubbles[0].translation = "我们一起学习中文然后回家"
    translations.save_document("01", document)
    return Embed3Store(root)


def test_detection_instances_survive_sorting_and_are_cleared(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    bubble = document.bubbles[0]
    assert bubble.detection is not None
    assert bubble.detection.box == bubble.box
    assert bubble.detection.sourceVersion == store.source_version("01")
    assert bubble.detection.textMask is not None and bubble.detection.bubbleMask is not None
    assert bubble.detection.textMask.width == 160
    files = [tmp_path / "translate" / asset.file for asset in (bubble.detection.textMask, bubble.detection.bubbleMask)]
    assert all(path.is_file() for path in files)
    bubble.edited = True
    translations.save_document("01", document)
    cleared = clear_detection(translations, "01")
    assert cleared.bubbles[0].id == bubble.id
    assert cleared.bubbles[0].detection is None
    assert all(not path.exists() for path in files)


def test_import_ignores_all_operator_style_fields(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    request = Embed3ImportRequest.model_validate({
        "fontId": font_id(), "fontSize": 900, "vertical": False, "rotation": 85,
        "color": "#ff0000", "lineHeight": 9, "features": ["dlig"],
        "letterSpacing": 60, "borders": [{"color": "#00ff00", "width": 40}],
    })
    result = store.prepare_import("01", request)
    layer = result.document.texts[0]
    assert layer.fontId == request.fontId
    assert 4 <= layer.fontSize <= 30
    assert layer.vertical
    assert abs(layer.rotation) <= 6
    assert layer.color == "#000000"
    assert layer.features == [] and layer.borders == [] and layer.letterSpacing == 0
    assert layer.lineHeight <= 1.5
    assert layer.text.replace("\n", "") == "我们一起学习中文然后回家"
    assert "学\n习" not in layer.text
    assert len(layer.text.split("\n")) == 2
    assert 100 <= layer.anchorX <= 220
    assert len(result.cleanup) == 1
    assert result.cleanup[0].color == "#ffffff"


def test_inverted_dialogue_uses_white_text_and_black_fill(tmp_path: Path) -> None:
    store = fixture_page(tmp_path, inverse=True)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    assert result.document.texts[0].color == "#ffffff"
    assert result.cleanup[0].color == "#000000"


def test_word_breaks_and_punctuation_use_soft_penalties() -> None:
    value = "我们一起学习中文"
    units = smart.graphemes(value)
    costs = smart.break_costs(value, units)
    wrapped, _ = smart.balanced_lines(units, [1.0] * len(units), costs, 3)
    assert "学\n习" not in wrapped
    assert wrapped.replace("\n", "") == value
    punctuation = smart.break_costs("（学习）。", smart.graphemes("（学习）。"))
    assert punctuation[1] >= 50
    assert punctuation[3] >= 50
    assert smart.graphemes("a\u0301文") == ["a\u0301", "文"]


@pytest.mark.parametrize("vertical", [True, False])
def test_projection_analysis_detects_rows_and_columns(vertical: bool) -> None:
    ink = np.zeros((240, 240), bool)
    for x in (15, 50):
        for y in range(15, 210, 26):
            ink[y:y + 18, x:x + 14] = True
    if not vertical:
        ink = ink.T.copy()
    direction, rotation, size, pitch, certain, lines = smart.typography(ink, "unknown")
    assert direction is vertical
    assert certain
    assert rotation == 0
    assert 12 <= size <= 22
    assert 1 <= pitch <= 1.5
    assert lines == 2


def test_textured_background_declines_solid_cleanup() -> None:
    pixels = np.full((120, 120, 3), 255, np.uint8)
    pixels[::2] = 180
    pixels[40:80, 45:75] = 0
    bubble = TranslateBubble(id="b", box={"x": 40, "y": 35, "w": 40, "h": 50}, order=0)
    text = np.zeros((120, 120), bool)
    text[35:85, 40:80] = True
    analysis = smart.analyse(pixels, bubble, 0, 0, text, np.ones((120, 120), bool))
    assert analysis.removal is None
    assert any("No automatic cleanup" in warning for warning in analysis.warnings)


@pytest.mark.parametrize("angle", [-3, 3])
def test_small_source_rotation_has_the_same_rendering_sign(angle: int) -> None:
    ink = np.zeros((260, 160), np.uint8)
    for x in (45, 80):
        for y in range(30, 230, 26):
            ink[y:y + 18, x:x + 14] = 1
    matrix = cv2.getRotationMatrix2D((80, 130), angle, 1)
    tilted = cv2.warpAffine(ink, matrix, (160, 260))
    vertical, rotation, _size, _pitch, _certain, _lines = smart.typography(tilted > 0, "vertical")
    assert vertical
    assert rotation == angle


def test_fitted_ink_stays_inside_the_balloon(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    layer = result.document.texts[0]
    with Image.open(store.text_cache_path(layer.renderedKey)) as block:
        ink = np.asarray(block.getchannel("A")) > 0
    assert layer.anchorOffsetX is not None and layer.anchorOffsetY is not None
    left = round(layer.anchorX - layer.anchorOffsetX)
    top = round(layer.y - layer.anchorOffsetY)
    right, bottom = left + layer.w, top + layer.h
    assert 0 <= left < right <= 320
    assert 0 <= top < bottom <= 480
    translations = store.translation_document("01")
    assert translations is not None
    entry = translations.bubbles[0]
    assert entry.detection is not None and entry.detection.bubbleMask is not None
    mask = store._detection_mask(entry.detection.bubbleMask, (left, top, right, bottom), store.page("01"))
    assert mask is not None
    assert ink.any() and np.all(mask[ink])


def test_shared_balloon_declines_independent_automatic_cleanup(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    other = document.bubbles[0].model_copy(deep=True)
    other.id = "second-entry"
    other.order = 1
    other.box.x += 8
    assert other.detection is not None
    other.detection.box = other.box.model_copy()
    document.bubbles.append(other)
    translations.save_document("01", document)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    assert not result.cleanup
    assert any("shared balloon" in warning for warning in result.warnings)


def test_missing_font_glyphs_are_reported_instead_of_silently_disappearing(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    document.bubbles[0].translation = "\U0010ffff"
    translations.save_document("01", document)
    with pytest.raises(ValueError, match="selected font cannot render"):
        store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    assert not store.document_path("01").exists()


def test_preview_is_non_destructive_and_cleanup_replays_after_detection_is_cleared(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), preview=True))
    assert result.token and result.previewUrl and result.cleanupPreviewUrl
    assert not store.document_path("01").exists()
    assert len(result.cleanup) == 1
    before = np.asarray(store.base_image("01")).copy()
    assert tuple(before[135, 135]) == (0, 0, 0)
    applied = store.apply_import("01", result.token, True)
    assert len(applied.document.fills) == 1
    clear_detection(TranslateStore(tmp_path), "01")
    reloaded = Embed3Store(tmp_path)
    filled = np.asarray(reloaded.apply_fills("01"))
    assert tuple(filled[135, 135]) == (255, 255, 255)
    assert tuple(filled[240, 35]) == tuple(before[240, 35])
    assert np.array_equal(np.asarray(reloaded.base_image("01")), before)
    layer = applied.document.texts[0]
    op = applied.document.fills[0].selection[0]
    assert op.mask is not None
    mask = reloaded.load_mask(op.mask)
    assert mask.shape == (op.h, op.w)
    flat, _ = render.flatten(reloaded, reloaded.page("01"), applied.document)
    assert flat.size == (320, 480)
    assert layer.renderedKey
    applied.document.fills[0].visible = False
    reloaded.save_document("01", applied.document)
    assert np.array_equal(np.asarray(reloaded.apply_fills("01")), before)


def test_preview_can_apply_text_without_cleanup(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), preview=True))
    applied = store.apply_import("01", result.token, False)
    assert applied.document.texts and not applied.document.fills


def test_raster_content_stamp_survives_reload_and_tracks_fill_edits(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    original = store.load_document("01").rasterVersion
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    applied = store.apply_import("01", result.token, True).document
    assert applied.rasterVersion != original
    assert Embed3Store(tmp_path).load_document("01").rasterVersion == applied.rasterVersion
    applied.texts[0].anchorX += 5
    moved = store.save_document("01", applied)
    assert moved.rasterVersion == applied.rasterVersion
    moved.fills[0].visible = False
    hidden = store.save_document("01", moved)
    assert hidden.rasterVersion != applied.rasterVersion
    hidden.fills[0].visible = True
    assert store.save_document("01", hidden).rasterVersion == applied.rasterVersion


def test_apply_refuses_to_overwrite_edits_made_after_preview(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), preview=True))
    document = store.load_document("01")
    document.rasterOpacity = 0.7
    store.save_document("01", document)
    with pytest.raises(ValueError, match="embedding edits changed"):
        store.apply_import("01", result.token, True)
    assert store.load_document("01").rasterOpacity == 0.7


def test_import_refuses_stale_source_and_changed_translations(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), preview=True))
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    document.bubbles[0].translation = "变更后的文本"
    translations.save_document("01", document)
    with pytest.raises(ValueError, match="translations changed"):
        store.apply_import("01", result.token, False)
    Image.new("RGB", (320, 480), "black").save(tmp_path / "raw" / "01.png")
    with pytest.raises(ValueError, match="source has changed"):
        store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))


def test_manual_layers_are_untouched_unless_explicitly_relaid_out(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    _, _, document = store.import_texts("01", Embed3ImportRequest(fontId=font_id()))
    document.texts[0].text = "手动\n换行"
    document.texts[0].fontSize = 45
    document.texts[0].anchorX = 77
    store.save_document("01", document)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    assert result.created == [] and result.updated == []
    assert result.document.texts[0].text == "手动\n换行"
    assert result.document.texts[0].anchorX == 77
    assert result.document.texts[0].fontSize == 45


def test_preview_api_and_mask_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture_page(tmp_path)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    client = TestClient(main.app)
    response = client.post("/api/embed3/pages/01/import-texts", json={"fontId": font_id(), "preview": True})
    assert response.status_code == 200, response.text
    proposal = response.json()
    for url in (proposal["previewUrl"], proposal["cleanupPreviewUrl"]):
        preview = client.get(url)
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "image/jpeg"
    assert client.get("/api/embed3/pages/01").json()["texts"] == []
    apply = client.post("/api/embed3/pages/01/import-texts/apply", json={"token": proposal["token"], "includeCleanup": True})
    assert apply.status_code == 200, apply.text
    assert len(apply.json()["document"]["fills"]) == 1
    invalid = client.post("/api/embed3/pages/01/selection", json={"selection": [{"kind": "mask", "x": 0, "y": 0, "mask": "../outside"}]})
    assert invalid.status_code == 422
    missing = client.post("/api/embed3/pages/01/selection", json={"selection": [{"kind": "mask", "x": 0, "y": 0, "mask": "a" * 64}]})
    assert missing.status_code == 422
    assert "detail" in missing.json()
