from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import cv2
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main
from app.embed3 import render, smart
from app.embed3 import text as text_engine
from app.embed3.fonts import registry
from app.embed3.store import Embed3Store
from app.embed3.review import ImportReview
from app.inpaint import registry as inpaint_registry
from app.jobs import Job, JobCancelled
from app.models import Embed3ImportChoice, Embed3ImportRequest, Embed3SelectionOp, TranslateBubble
from app.translate import clear_detection, detect_page_layout
from app.translate_store import TranslateStore
from app.vision.base import LayoutRegion, LayoutResult
from app.workspace import Workspace


def font_id() -> str:
    font = registry.default_font()
    if font is None:
        pytest.skip("no fonts under .fonts/")
    return font.id


def set_opaque(store: Embed3Store, document=None) -> None:
    """Saved documents default to 70% opacity; these assertions check fill pixels."""
    document = document or store.load_document("01")
    document.rasterOpacity = 1.0
    store.save_document("01", document)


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
        "color": "#ff0000", "lineHeight": 1.35, "features": ["dlig"],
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
    assert layer.lineHeight == 1.35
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
    direction, rotation, size, certain, lines = smart.typography(ink, "unknown")
    assert direction is vertical
    assert certain
    assert rotation == 0
    assert 12 <= size <= 22
    assert lines == 2


def test_import_uses_the_style_line_height_for_typography(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), lineHeight=1.4))
    entry = result.entries[0]
    assert entry.basic.lineHeight == 1.4
    assert entry.analyzed is not None and entry.analyzed.lineHeight == 1.4
    for layer in (entry.basic, entry.analyzed):
        assert layer is not None
        assert layer.renderedKey and store.text_cache_path(layer.renderedKey).is_file()
    default = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    assert default.entries[0].basic.lineHeight == 1.2


def test_typography_reports_a_font_size_not_an_ink_width() -> None:
    """Projection bands measure glyph ink (~0.88 em), so the estimate scales back up."""
    face = registry.face(font_id())
    block = text_engine.render(face, "我们一起学习中文", size=100.0, vertical=True, line_height=1.0)
    ink = np.asarray(block.image.getchannel("A")) > 0
    _vertical, _rotation, size, _certain, _lines = smart.typography(ink, "vertical")
    assert 0.9 <= size / 100 <= 1.08


def test_fitted_size_follows_the_source_lettering(tmp_path: Path) -> None:
    face = registry.face(font_id())
    source, size = "我们一起学习\n中文然后回家", 40.0
    block = text_engine.render(face, source, size=size, vertical=True, line_height=1.0)
    ink = np.asarray(block.image.getchannel("A")) > 0
    rows = np.nonzero(ink.any(axis=1))[0]
    cols = np.nonzero(ink.any(axis=0))[0]
    page = Image.new("RGB", (800, 1000), (250, 248, 244))
    draw = ImageDraw.Draw(page)
    center = (400, 500)
    half_w = (cols[-1] - cols[0]) * 1.1
    half_h = (rows[-1] - rows[0]) * 1.1
    balloon = (int(center[0] - half_w), int(center[1] - half_h),
               int(center[0] + half_w), int(center[1] + half_h))
    draw.ellipse(balloon, fill=(255, 255, 255), outline=(15, 15, 15), width=4)
    left, top = center[0] - block.width // 2, center[1] - block.height // 2
    layer = Image.fromarray((ink * 255).astype(np.uint8), "L")
    page.paste(Image.new("RGB", layer.size, (0, 0, 0)), (left, top), layer)
    (tmp_path / "raw").mkdir()
    page.save(tmp_path / "raw" / "01.png")

    mask_page = Image.new("L", (800, 1000), 0)
    ImageDraw.Draw(mask_page).ellipse(balloon, fill=1)
    text_mask = np.zeros((1000, 800), bool)
    text_mask[top + rows[0]:top + rows[-1] + 1, left + cols[0]:left + cols[-1] + 1] = True

    class Detector:
        id = "sizing"

        def detect(self, image: Image.Image) -> LayoutResult:
            return LayoutResult(regions=[LayoutRegion(
                left + cols[0], top + rows[0], cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1,
                kind="inside_bubble", score=0.95, text_mask=text_mask,
                bubble_mask=np.asarray(mask_page) > 0,
            )])

    translations = TranslateStore(tmp_path)
    detect_page_layout(translations, translations.page("01"), Detector())
    document = translations.load_document("01")
    document.bubbles[0].translation = "我们现在一起学习中文然后回家"
    translations.save_document("01", document)
    store = Embed3Store(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=face.info.id))
    fitted = result.entries[0].analyzed
    assert fitted is not None
    assert 0.9 * size <= fitted.fontSize <= 1.1 * size


def test_text_uses_more_of_the_balloon_than_the_cleanup_fill() -> None:
    pixels = np.full((200, 200, 3), 255, np.uint8)
    pixels[90:110, 90:110] = 0
    balloon = np.zeros((200, 200), np.uint8)
    cv2.circle(balloon, (100, 100), 80, 1, -1)
    text = np.zeros((200, 200), bool)
    text[90:110, 90:110] = True
    bubble = TranslateBubble(id="margin", order=0, box={"x": 88, "y": 88, "w": 24, "h": 24})
    analysis = smart.analyse(pixels, bubble, 0, 0, text, balloon > 0)
    assert analysis.removal is not None
    assert int(analysis.safe.sum()) > int(analysis.removal.sum())
    assert np.all(analysis.safe[analysis.removal])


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


def test_cleanup_repaints_the_balloon_when_the_text_mask_under_covers() -> None:
    pixels = np.full((200, 200, 3), 255, np.uint8)
    pixels[80:120, 60:140] = 0
    balloon = np.zeros((200, 200), np.uint8)
    cv2.circle(balloon, (100, 100), 85, 1, -1)
    detected = np.zeros((200, 200), bool)
    detected[80:120, 60:100] = True  # the right half of the lettering was missed
    bubble = TranslateBubble(id="under", order=0, box={"x": 58, "y": 78, "w": 84, "h": 44})
    analysis = smart.analyse(pixels, bubble, 0, 0, detected, balloon > 0)
    assert analysis.removal is not None
    assert analysis.removal[100, 120]
    assert not analysis.removal[100, 10]
    # The protective margin keeps the balloon outline out of the fill.
    assert not analysis.removal[100, 18]


@pytest.mark.parametrize("angle", [-3, 3])
def test_small_source_rotation_has_the_same_rendering_sign(angle: int) -> None:
    ink = np.zeros((260, 160), np.uint8)
    for x in (45, 80):
        for y in range(30, 230, 26):
            ink[y:y + 18, x:x + 14] = 1
    matrix = cv2.getRotationMatrix2D((80, 130), angle, 1)
    tilted = cv2.warpAffine(ink, matrix, (160, 260))
    vertical, rotation, _size, _certain, _lines = smart.typography(tilted > 0, "vertical")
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


def test_overlapping_entries_decline_independent_automatic_cleanup(tmp_path: Path) -> None:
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
    assert any("overlaps another text entry" in warning for warning in result.warnings)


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
    set_opaque(store, applied.document)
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


def test_outside_text_uses_only_box_metrics_without_analysis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = fixture_page(tmp_path, inverse=True)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    document.bubbles[0].kind = "outside_bubble"
    document.bubbles[0].translation = "学习\n中文"
    translations.save_document("01", document)

    def forbidden(*args, **kwargs):
        raise AssertionError("outside text must not perform pixel analysis or wrapping")

    monkeypatch.setattr(smart, "analyse", forbidden)
    monkeypatch.setattr(smart, "break_costs", forbidden)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    entry = result.entries[0]
    assert entry.analyzed is None and entry.cleanup is None
    layer = entry.basic
    assert layer.text == "学习\n中文"
    assert layer.color == "#000000" and layer.rotation == 0
    assert layer.vertical and layer.w <= 64 and layer.h <= 188
    assert {source.kind for source in layer.selections} == {"box", "text", "bubble"}


def test_per_entry_basic_style_and_cleanup_are_independent(tmp_path: Path) -> None:
    store = fixture_page(tmp_path, inverse=True)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), preview=True))
    entry = result.entries[0]
    choice = Embed3ImportChoice(id=entry.id, useAnalysis=False, applyCleanup=True)
    applied = store.apply_import("01", result.token, False, [choice])
    assert len(applied.document.fills) == 1
    assert applied.document.texts[0].text == "我们一起学习中文然后回家"
    assert applied.document.texts[0].color == "#000000"
    assert entry.analyzed is not None and entry.analyzed.color == "#ffffff"
    assert applied.document.texts[0].fontSize == entry.basic.fontSize


def test_cleanup_can_be_applied_without_importing_text(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    choice = Embed3ImportChoice(id=result.entries[0].id, importText=False, applyCleanup=True)
    applied = store.apply_import("01", result.token, False, [choice])
    assert not applied.document.texts and not applied.created
    assert len(applied.document.fills) == 1
    set_opaque(store, applied.document)
    assert tuple(np.asarray(store.apply_fills("01"))[135, 135]) == (255, 255, 255)


def test_cleanup_repaints_glyphs_the_detected_text_mask_missed(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    bubble = document.bubbles[0]
    assert bubble.detection is not None
    # Detector text masks often stop short, leaving the last glyphs unpainted.
    partial = np.zeros((240, 160), bool)
    partial[65:80, 66:98] = True
    bubble.detection.textMask = translations.write_instance_mask("01", partial)
    bubble.detection.textMasks = []
    translations.save_document("01", document)
    before = np.asarray(store.base_image("01")).copy()
    assert tuple(before[305, 135]) == (0, 0, 0)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    choice = Embed3ImportChoice(id=result.entries[0].id, importText=False, applyCleanup=True)
    store.apply_import("01", result.token, False, [choice])
    set_opaque(store)
    filled = np.asarray(store.apply_fills("01"))
    assert tuple(filled[140, 135]) == (255, 255, 255)
    assert tuple(filled[305, 135]) == (255, 255, 255)
    assert tuple(filled[240, 36]) == tuple(before[240, 36])


def test_cleanup_can_replace_or_merge_existing_raster_fills(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    first = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    choices = [Embed3ImportChoice(id=first.entries[0].id, importText=False, applyCleanup=True)]
    applied = store.apply_import("01", first.token, False, choices)
    assert len(applied.document.fills) == 1
    old_id = applied.document.fills[0].id

    # An old, wrong fill: the whole page painted red.
    document = store.load_document("01")
    document.fills[0].color = "#ff0000"
    document.fills[0].selection = [Embed3SelectionOp(kind="rect", x=0, y=0, w=320, h=480)]
    store.save_document("01", document)

    again = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), overwrite=True))
    entry = again.entries[0]
    assert entry.cleanup is not None  # still proposed although a fill already exists
    retry = [Embed3ImportChoice(id=entry.id, applyCleanup=True)]

    def preview(remove: bool) -> np.ndarray:
        url = store.preview_import_choices("01", again.token, retry, True, remove)
        key = url.rsplit("/", 1)[-1].removesuffix(".jpg")
        with Image.open(store.import_asset_path(key, "jpg")) as image:
            return np.asarray(image.convert("RGB"))

    merged, cleared = preview(False), preview(True)
    # A grayscale page flattens to L, so the red page is dark grey here.
    assert int(merged[5, 5].max()) < 120
    assert int(cleared[5, 5].min()) > 200

    kept = store.apply_import("01", again.token, False, retry)
    assert [fill.id for fill in kept.document.fills] == [old_id, entry.cleanup.id]

    third = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), overwrite=True))
    replacement = [Embed3ImportChoice(id=third.entries[0].id, applyCleanup=True)]
    replaced = store.apply_import("01", third.token, False, replacement, True)
    assert len(replaced.document.fills) == 1
    assert replaced.document.fills[0].id != old_id
    assert tuple(np.asarray(store.apply_fills("01"))[5, 5]) == (255, 255, 255)


def test_unchecked_existing_entry_keeps_its_manual_changes(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    _, _, document = store.import_texts("01", Embed3ImportRequest(fontId=font_id()))
    document.texts[0].text = "手动"
    document.texts[0].anchorX = 77
    store.render_layer(document.texts[0])
    store.save_document("01", document)
    proposal = store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), overwrite=True))
    choice = Embed3ImportChoice(id=proposal.entries[0].id, importText=False)
    applied = store.apply_import("01", proposal.token, False, [choice])
    assert applied.document.texts[0].text == "手动"
    assert applied.document.texts[0].anchorX == 77
    assert not applied.updated


def test_exact_cleanup_tint_is_preview_only(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    choices = [Embed3ImportChoice(id=result.entries[0].id, importText=False, applyCleanup=True)]
    tinted_url = store.preview_import_choices("01", result.token, choices, False)
    clean_url = store.preview_import_choices("01", result.token, choices, True)
    choices[0].applyCleanup = False
    plain_url = store.preview_import_choices("01", result.token, choices, False)

    def preview(url: str) -> np.ndarray:
        key = url.rsplit("/", 1)[-1].removesuffix(".jpg")
        with Image.open(store.import_asset_path(key, "jpg")) as image:
            return np.asarray(image.convert("RGB"))

    tinted, clean, plain = preview(tinted_url), preview(clean_url), preview(plain_url)
    assert int(tinted[135, 135, 2]) > int(tinted[135, 135, 0]) + 25
    assert int(clean[135, 135].min()) > 240
    assert int(plain[135, 135].max()) < 20
    assert np.array_equal(tinted[10:20, 10:20], plain[10:20, 10:20])
    assert not store.document_path("01").exists()
    choices[0].applyCleanup = True
    applied = store.apply_import("01", result.token, False, choices)
    assert not applied.document.texts
    set_opaque(store, applied.document)
    assert tuple(np.asarray(store.apply_fills("01"))[135, 135]) == (255, 255, 255)


def test_selection_sources_snapshot_multiple_masks_and_survive_detection_clear(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    detection = document.bubbles[0].detection
    assert detection is not None
    extra = np.zeros((240, 160), bool)
    extra[55:60, 65:70] = True
    detection.textMasks.append(translations.write_instance_mask("01", extra))
    translations.save_document("01", document)
    proposal = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    entry = proposal.entries[0]
    sources = entry.basic.selections
    assert sum(source.kind == "text" for source in sources) == 2
    assert sum(source.kind == "bubble" for source in sources) == 1
    box = next(source for source in sources if source.kind == "box")
    assert box.selection[0].kind == "rect" and box.selection[0].x == 132
    store.apply_import("01", proposal.token, False)
    clear_detection(translations, "01")
    reloaded = store.load_document("01")
    for source in reloaded.texts[0].selections:
        path, coverage, count = store.selection_preview("01", source.selection, "hi")
        assert path.is_file() and count > 0 and coverage > 0


def test_shared_balloon_allows_safe_disjoint_cleanups(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    first = document.bubbles[0]
    second = first.model_copy(deep=True)
    second.id, second.order = "second", 1
    first.box.w = second.box.w = 16
    second.box.x = 180
    for entry, x in ((first, 66), (second, 90)):
        mask = np.zeros((240, 160), bool)
        mask[65:168, x:x + 8] = True
        assert entry.detection is not None
        entry.detection.box = entry.box.model_copy()
        entry.detection.textMask = translations.write_instance_mask("01", mask)
        entry.detection.textMasks = []
    document.bubbles.append(second)
    translations.save_document("01", document)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    assert len(result.entries) == 2 and len(result.cleanup) == 2
    assert all(entry.cleanup is not None for entry in result.entries)
    tinted_url = store.preview_import_choices("01", result.token, [
        Embed3ImportChoice(id=entry.id, importText=False, applyCleanup=True) for entry in result.entries
    ], False)
    key = tinted_url.rsplit("/", 1)[-1].removesuffix(".jpg")
    with Image.open(store.import_asset_path(key, "jpg")) as image:
        tint = np.asarray(image.convert("RGB"))
    for x in (135, 181):
        assert int(tint[135, x, 2]) > int(tint[135, x, 0]) + 25
    choices = [
        Embed3ImportChoice(id=result.entries[0].id, useAnalysis=False, applyCleanup=True),
        Embed3ImportChoice(id=result.entries[1].id, applyCleanup=False),
    ]
    applied = store.apply_import("01", result.token, False, choices)
    assert len(applied.document.texts) == 2 and len(applied.document.fills) == 1
    set_opaque(store, applied.document)
    pixels = np.asarray(store.apply_fills("01"))
    assert tuple(pixels[135, 135]) == (255, 255, 255)
    assert tuple(pixels[135, 181]) == (0, 0, 0)
    assert applied.document.texts[0].text == result.entries[0].basic.text
    assert result.entries[1].analyzed is not None
    assert applied.document.texts[1].text == result.entries[1].analyzed.text


def test_missing_imported_selection_asset_is_reported_before_any_document_is_saved(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    proposal = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    source = next(source for source in proposal.entries[0].basic.selections if source.kind == "bubble")
    key = source.selection[0].mask
    assert key is not None
    store.mask_asset_path(key).unlink()
    with pytest.raises(OSError):
        store.apply_import("01", proposal.token, False)
    assert not store.document_path("01").exists()


def test_background_sampling_tolerates_sparse_ink_but_rejects_texture() -> None:
    pixels = np.full((150, 150, 3), 255, np.uint8)
    pixels[60:90, 60:90] = 0
    rng = np.random.default_rng(42)
    pixels[rng.random((150, 150)) < 0.035] = 0
    mask = np.zeros((150, 150), bool)
    mask[55:95, 55:95] = True
    balloon = np.zeros((150, 150), np.uint8)
    cv2.circle(balloon, (75, 75), 65, 1, -1)
    bubble = TranslateBubble(id="sample", order=0, box={"x": 55, "y": 55, "w": 40, "h": 40})
    assert smart.analyse(pixels, bubble, 0, 0, mask, balloon > 0).removal is not None
    pixels[::2] = 180
    assert smart.analyse(pixels, bubble, 0, 0, mask, balloon > 0).removal is None


def test_fill_on_temporary_mask_preserves_saved_user_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = fixture_page(tmp_path)
    proposal = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    document = store.apply_import("01", proposal.token, False).document
    document.selection = [Embed3SelectionOp(kind="rect", x=1, y=1, w=8, h=8)]
    store.save_document("01", document)
    cleanup_source = next(source for source in document.texts[0].selections if source.kind == "cleanup")
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    client = TestClient(main.app)
    response = client.post("/api/embed3/pages/01/fill", json={
        "color": "#ffffff", "selection": [op.model_dump() for op in cleanup_source.selection],
        "preserveSelection": True,
    })
    assert response.status_code == 200, response.text
    saved = store.load_document("01")
    assert saved.selection == document.selection
    assert saved.fills[-1].selection == cleanup_source.selection


def test_preview_choice_api_rejects_invalid_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture_page(tmp_path)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    client = TestClient(main.app)
    proposal = client.post("/api/embed3/pages/01/import-texts", json={"fontId": font_id(), "preview": True}).json()
    choice = {"id": proposal["entries"][0]["id"], "importText": True, "useAnalysis": False, "applyCleanup": True}
    preview = client.post("/api/embed3/pages/01/import-texts/preview", json={
        "token": proposal["token"], "choices": [choice], "removeRaster": True,
    })
    assert preview.status_code == 200, preview.text
    assert client.get(preview.json()["url"]).status_code == 200
    for choices in ([], [choice, choice], [{**choice, "id": "unknown"}]):
        response = client.post("/api/embed3/pages/01/import-texts/apply", json={"token": proposal["token"], "choices": choices})
        assert response.status_code == 409, response.text
    assert client.get("/api/embed3/pages/01").json()["texts"] == []


def outside_proposal(root: Path):
    store = fixture_page(root)
    translations = TranslateStore(root)
    document = translations.load_document("01")
    document.bubbles[0].kind = "outside_bubble"
    translations.save_document("01", document)
    return store, store.prepare_import("01", Embed3ImportRequest(fontId=font_id(), preview=True))


def test_review_outside_analysis_is_opt_in_cached_and_independent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, result = outside_proposal(tmp_path)
    entry = result.entries[0]
    review = ImportReview(store)
    choice = Embed3ImportChoice(id=entry.id, useAnalysis=False, cleanupMode="none")
    analyze = smart.analyse
    calls = []

    def measured(*args, **kwargs):
        calls.append(1)
        return analyze(*args, **kwargs)

    monkeypatch.setattr(smart, "analyse", measured)
    basic = review.preview("01", result.token, [choice], False)
    assert not calls and basic.layers[0] == entry.basic
    choice.useAnalysis = True
    analyzed = review.preview("01", result.token, [choice], False)
    assert len(calls) == 1
    assert analyzed.layers[0].bubbleId == entry.basic.bubbleId
    choice.cleanupMode = "color"
    choice.maskGrow = 2
    cleaned = review.preview("01", result.token, [choice], True)
    assert len(calls) == 1 and cleaned.states[0].status == "ready"
    assert cleaned.layers == analyzed.layers
    choice.useAnalysis = False
    assert review.preview("01", result.token, [choice], True).layers[0] == entry.basic
    choice.useAnalysis = True
    assert review.preview("01", result.token, [choice], True).layers == analyzed.layers
    assert len(calls) == 1
    assert not store.document_path("01").exists()


@pytest.mark.parametrize("model", ["lama", "aot", "rorem", "flux2", "flux3"])
def test_review_model_generation_is_explicit_cached_and_persistent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    import shutil
    from app.embed3 import store as store_module

    store, result = outside_proposal(tmp_path)
    source_bytes = store.page("01").path.read_bytes()
    entry = result.entries[0]
    mask = next(source for source in entry.basic.selections if source.kind == "text")
    choice = Embed3ImportChoice(
        id=entry.id, importText=False, useAnalysis=False, cleanupMode=model, maskId=mask.id, seed=19,
    )
    calls = []

    def infer(image, selected, model_id, options):
        calls.append((model_id, options))
        assert selected.any()
        return np.full_like(image, 200)

    monkeypatch.setattr(inpaint_registry, "remove_mask", infer)
    review = ImportReview(store)
    before = review.preview("01", result.token, [choice], True)
    assert before.states[0].status == "pending" and not calls
    with pytest.raises(ValueError, match="generate cleanup"):
        store.apply_import("01", result.token, False, [choice])
    assert not calls and not store.document_path("01").exists()

    review.generate("01", result.token, [choice], False, Job("test"))
    assert len(calls) == 1 and calls[0][0] == model and calls[0][1]["seed"] == 19
    ready = review.preview("01", result.token, [choice], True)
    assert ready.states[0].status == "ready"
    original_key = ready.states[0].key
    choice.maskGrow = 3
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    choice.maskGrow = 0
    assert review.preview("01", result.token, [choice], True).states[0].key == original_key
    review.generate("01", result.token, [choice], False, Job("test"))
    assert len(calls) == 1
    # Changing typography must not invalidate cleanup.
    choice.useAnalysis = True
    assert review.preview("01", result.token, [choice], True).states[0].status == "ready"
    choice.seed = 20
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    choice.seed = 19
    applied = store.apply_import("01", result.token, False, [choice])
    patch = applied.document.fills[0].patch
    assert patch is not None and patch.model == model and patch.seed == 19
    assert store.patch_asset_path(patch.key).is_file()
    assert store.page("01").path.read_bytes() == source_bytes
    set_opaque(store, applied.document)

    # Neither a cold replay nor export depends on the disposable preview cache.
    shutil.rmtree(tmp_path / ".cache" / "embed-v3")
    monkeypatch.setattr(store_module, "_composite_cache", {})
    fresh = Embed3Store(tmp_path)
    pixels = fresh.composite_array("01")
    assert tuple(pixels[135, 135]) == (200, 200, 200)
    assert tuple(pixels[10, 10]) == (255, 255, 255)
    exported = render.export_page(fresh, "01")
    assert exported["mode"] == "gray"
    with Image.open(fresh.export_path("01")) as image:
        assert image.mode == "L" and image.getpixel((135, 135)) == 200
    assert len(calls) == 1


def test_review_model_cache_restores_a_b_a_and_tracks_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, useAnalysis=False, cleanupMode="lama")
    calls = []

    def infer(image, mask, model, options):
        calls.append(model)
        return image.copy()

    monkeypatch.setattr(inpaint_registry, "remove_mask", infer)
    review = ImportReview(store)
    for model in ("lama", "aot", "lama"):
        choice.cleanupMode = model
        review.generate("01", result.token, [choice], False, Job("test"))
    assert calls == ["lama", "aot"]
    choice.flatFill = False
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    choice.flatFill = True
    choice.prompt = "new prompt"
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    choice.prompt = ""
    assert review.preview("01", result.token, [choice], True).states[0].status == "ready"


def test_review_cleanup_baseline_and_raster_opacity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.models import Embed3FillOp

    store = fixture_page(tmp_path)
    document = store.load_document("01")
    document.fills = [Embed3FillOp(id="old", color="#646464", selection=[
        Embed3SelectionOp(kind="rect", x=0, y=0, w=320, h=480),
    ])]
    document.rasterOpacity = 0.5
    store.save_document("01", document)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    entry = result.entries[0]
    source = next(source for source in entry.basic.selections if source.kind == "box")
    choice = Embed3ImportChoice(id=entry.id, importText=False, cleanupMode="lama", maskId=source.id)
    inputs = []

    def infer(image, mask, model, options):
        inputs.append(image.copy())
        return np.full_like(image, 200)

    monkeypatch.setattr(inpaint_registry, "remove_mask", infer)
    review = ImportReview(store)
    review.generate("01", result.token, [choice], False, Job("test"))
    assert np.all(inputs[0] == 100)  # opacity has not already been applied
    assert review.preview("01", result.token, [choice], True, True).states[0].status == "pending"
    applied = store.apply_import("01", result.token, False, [choice])
    assert len(applied.document.fills) == 2
    assert tuple(store.composite_array("01")[135, 135]) == (100, 100, 100)
    # Undo/redo is just document replay, with no inference.
    store.save_document("01", document)
    assert tuple(store.composite_array("01")[135, 135]) == (50, 50, 50)
    store.save_document("01", applied.document)
    assert tuple(store.composite_array("01")[135, 135]) == (100, 100, 100)
    assert len(inputs) == 1


def test_review_cancellation_or_stale_inference_never_commits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, cleanupMode="flux2", useAnalysis=False)
    job = Job("test")

    def cancel(image, mask, model, options):
        job.cancel_requested = True
        return image.copy()

    monkeypatch.setattr(inpaint_registry, "remove_mask", cancel)
    with pytest.raises(JobCancelled):
        ImportReview(store).generate("01", result.token, [choice], False, job)
    assert not store.document_path("01").exists()
    assert ImportReview(store).preview("01", result.token, [choice], True).states[0].status == "pending"

    def stale(image, mask, model, options):
        store.save_document("01", store.load_document("01"))
        return image.copy()

    monkeypatch.setattr(inpaint_registry, "remove_mask", stale)
    with pytest.raises(ValueError, match="embedding edits changed"):
        ImportReview(store).generate("01", result.token, [choice], False, Job("test"))
    assert not list((store.output_dir / "patches").glob("*.png"))


def test_review_rejects_changed_detection_mask_and_invalid_mask_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, cleanupMode="color", maskId="unknown")
    with pytest.raises(ValueError, match="mask is unavailable"):
        ImportReview(store).preview("01", result.token, [choice], False)
    translation = store.translation_document("01")
    assert translation is not None and translation.bubbles[0].detection is not None
    asset = translation.bubbles[0].detection.textMask
    assert asset is not None
    Image.new("1", (asset.width, asset.height)).save(store.translate_dir / asset.file)
    with pytest.raises(ValueError, match="detection masks changed"):
        store.apply_import("01", result.token, False)
    original = smart.basic_text

    def change_during_prepare(*args, **kwargs):
        Image.new("1", (asset.width, asset.height), 1).save(store.translate_dir / asset.file)
        return original(*args, **kwargs)

    monkeypatch.setattr(smart, "basic_text", change_during_prepare)
    with pytest.raises(ValueError, match="detection masks changed while preparing"):
        store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))


def test_review_patch_assets_are_validated_before_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, cleanupMode="lama", useAnalysis=False)
    monkeypatch.setattr(inpaint_registry, "remove_mask", lambda image, *args: image.copy())
    review = ImportReview(store)
    review.generate("01", result.token, [choice], False, Job("test"))
    _proposal, _result, fills, _states, _masks = review.resolve("01", result.token, [choice])
    patch = fills[0].patch
    assert patch is not None
    Image.new("RGBA", (patch.w, patch.h)).save(store.patch_asset_path(patch.key))
    with pytest.raises(ValueError, match="patch is corrupt"):
        store.apply_import("01", result.token, False, [choice])
    assert not store.document_path("01").exists()


def test_review_generate_and_preview_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    store, result = outside_proposal(tmp_path)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    monkeypatch.setattr(inpaint_registry, "remove_mask", lambda image, *args: np.full_like(image, 180))
    client = TestClient(main.app)
    choice = Embed3ImportChoice(id=result.entries[0].id, cleanupMode="aot", importText=False).model_dump()
    body = {"token": result.token, "choices": [choice]}
    response = client.post("/api/embed3/pages/01/import-texts/generate", json=body)
    assert response.status_code == 200, response.text
    job_id = response.json()["id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            break
        time.sleep(0.01)
    assert job["status"] == "done", job
    response = client.post("/api/embed3/pages/01/import-texts/preview", json={
        **body, "selectedId": result.entries[0].id, "showCleaned": True,
    })
    assert response.status_code == 200, response.text
    assert response.json()["states"][0]["status"] == "ready"
    assert client.get(response.json()["url"]).status_code == 200
    assert not store.document_path("01").exists()
    applied = client.post("/api/embed3/pages/01/import-texts/apply", json=body)
    assert applied.status_code == 200, applied.text
    assert applied.json()["document"]["fills"][0]["patch"]["model"] == "aot"


@pytest.mark.parametrize("kind", ["box", "text", "bubble", "cleanup"])
def test_review_mask_choice_and_growth_are_reflected_in_color_cleanup(tmp_path: Path, kind: str) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    entry = result.entries[0]
    source = next(source for source in entry.basic.selections if source.kind == kind)
    choice = Embed3ImportChoice(id=entry.id, importText=False, cleanupMode="color", maskId=source.id)
    review = ImportReview(store)
    _proposal, _result, original, states, _masks = review.resolve("01", result.token, [choice])
    assert states[0].status == "ready"
    first = original[0].selection[0]
    choice.maskGrow = 4
    _proposal, _result, grown, _states, _masks = review.resolve("01", result.token, [choice])
    second = grown[0].selection[0]
    assert second.w > first.w and second.h > first.h
    assert second.mask != first.mask
    assert not store.document_path("01").exists()


def test_review_masks_protect_neighbors_and_empty_preview_does_not_block_text(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    translations = TranslateStore(tmp_path)
    document = translations.load_document("01")
    first = document.bubbles[0]
    second = first.model_copy(deep=True)
    second.id, second.order, second.translation = "neighbor", 1, "Sample"
    document.bubbles.append(second)
    translations.save_document("01", document)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    choices = [Embed3ImportChoice(id=entry.id, cleanupMode="none") for entry in result.entries]
    preview = ImportReview(store).preview("01", result.token, choices, False, selected_id=first.id)
    assert len(preview.layers) == 2  # an empty safe mask must not block text-only review
    choices[0].cleanupMode = "color"
    with pytest.raises(ValueError, match="mask is empty"):
        store.apply_import("01", result.token, False, choices)

    document.bubbles[1].box.x += 30
    document.bubbles[1].box.w = 15
    translations.save_document("01", document)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    choices = [Embed3ImportChoice(id=entry.id, cleanupMode="none") for entry in result.entries]
    choices[0].cleanupMode = "color"
    choices[0].maskId = next(source.id for source in result.entries[0].basic.selections if source.kind == "bubble")
    _proposal, _result, fills, states, _masks = ImportReview(store).resolve("01", result.token, choices)
    assert any("protect" in warning for warning in states[0].warnings)
    mask = store.selection_mask("01", store.load_document("01"), fills[0].selection)
    box = document.bubbles[1].box
    assert not mask[box.y:box.y + box.h, box.x:box.x + box.w].any()


def test_review_selection_highlight_stays_blue_on_grayscale(tmp_path: Path) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, useAnalysis=False, cleanupMode="none")
    preview = ImportReview(store).preview("01", result.token, [choice], True, selected_id=choice.id, original=True)
    key = preview.url.rsplit("/", 1)[-1].removesuffix(".jpg")
    with Image.open(store.import_asset_path(key, "jpg")) as image:
        assert image.mode == "RGB"
        red, green, blue = image.getpixel((160, 130))
        assert blue > red + 50 and green > red
    assert not store.document_path("01").exists()


def test_review_changed_model_stamp_invalidates_only_that_cached_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.embed3 import review as review_module

    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, useAnalysis=False, cleanupMode="lama")
    monkeypatch.setattr(inpaint_registry, "remove_mask", lambda image, *args: image.copy())
    monkeypatch.setattr(review_module, "_model_stamp", lambda model, upsample=False: ["v1", model])
    review = ImportReview(store)
    review.generate("01", result.token, [choice], False, Job("test"))
    assert review.preview("01", result.token, [choice], True).states[0].status == "ready"
    monkeypatch.setattr(review_module, "_model_stamp", lambda model, upsample=False: ["v2", model])
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    monkeypatch.setattr(review_module, "_model_stamp", lambda model, upsample=False: ["v1", model])
    assert review.preview("01", result.token, [choice], True).states[0].status == "ready"


def test_review_flux3_upsampling_changes_result_cache_and_returns_to_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, useAnalysis=False, cleanupMode="flux3")
    calls = []

    def infer(image, mask, model, options):
        calls.append(options["upsamplePrompt"])
        return image.copy()

    monkeypatch.setattr(inpaint_registry, "remove_mask", infer)
    review = ImportReview(store)
    review.generate("01", result.token, [choice], False, Job("test"))
    original = review.preview("01", result.token, [choice], True).states[0]
    choice.upsamplePrompt = True
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    review.generate("01", result.token, [choice], False, Job("test"))
    expanded = review.preview("01", result.token, [choice], True).states[0]
    assert expanded.status == "ready" and expanded.key != original.key
    choice.upsamplePrompt = False
    review.generate("01", result.token, [choice], False, Job("test"))
    assert calls == [False, True]
    assert review.preview("01", result.token, [choice], True).states[0].key == original.key


def test_review_failed_or_pre_cancelled_generation_keeps_plan_retryable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, result = outside_proposal(tmp_path)
    choice = Embed3ImportChoice(id=result.entries[0].id, useAnalysis=False, cleanupMode="lama")
    calls = []

    def fail(*args):
        calls.append(1)
        raise RuntimeError("model failed")

    monkeypatch.setattr(inpaint_registry, "remove_mask", fail)
    review = ImportReview(store)
    cancelled = Job("test")
    cancelled.cancel_requested = True
    with pytest.raises(JobCancelled):
        review.generate("01", result.token, [choice], False, cancelled)
    assert not calls
    with pytest.raises(RuntimeError, match="model failed"):
        review.generate("01", result.token, [choice], False, Job("test"))
    assert review.preview("01", result.token, [choice], True).states[0].status == "pending"
    assert not store.document_path("01").exists()
    monkeypatch.setattr(inpaint_registry, "remove_mask", lambda image, *args: image.copy())
    review.generate("01", result.token, [choice], False, Job("test"))
    assert review.preview("01", result.token, [choice], True).states[0].status == "ready"

def test_import_default_cleanup_applies_inside_balloons_only() -> None:
    from app.models import (
        Embed3FillOp, Embed3ImportEntry, Embed3ImportResult, Embed3PageDoc, Embed3TextLayer,
    )

    layer = Embed3TextLayer(id="text-1", anchorX=10, y=20, text="你好")
    inside = Embed3ImportEntry(id="in", order=0, kind="inside_bubble", basic=layer)
    outside = Embed3ImportEntry(
        id="out", order=1, kind="outside_bubble", basic=layer.model_copy(deep=True),
    )
    inside.cleanup = Embed3FillOp(id="fill-in")
    outside.cleanup = Embed3FillOp(id="fill-out")
    result = Embed3ImportResult(
        created=[], updated=[],
        document=Embed3PageDoc(pageId="01", sourceFile="01.png"),
        entries=[inside, outside],
    )

    default = ImportReview.choices(result, None, include_cleanup=True)
    assert [choice.applyCleanup for choice in default] == [True, False]
    assert [choice.id for choice in default] == ["in", "out"]

def test_preview_api_uses_the_requested_cleanup_opacity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    fixture_page(tmp_path)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    client = TestClient(main.app)
    proposal = client.post(
        "/api/embed3/pages/01/import-texts", json={"fontId": font_id(), "preview": True},
    ).json()
    choice = {"id": proposal["entries"][0]["id"], "importText": False, "applyCleanup": True}

    def preview(opacity: float) -> np.ndarray:
        response = client.post("/api/embed3/pages/01/import-texts/preview", json={
            "token": proposal["token"], "choices": [choice],
            "showCleaned": True, "cleanupOpacity": opacity,
        })
        assert response.status_code == 200, response.text
        image = client.get(response.json()["url"])
        assert image.status_code == 200
        with Image.open(io.BytesIO(image.content)) as opened:
            return np.asarray(opened.convert("RGB"))

    opaque = preview(1.0)
    blended = preview(0.7)
    assert int(opaque[135, 135].min()) > 240
    assert 150 <= int(blended[135, 135].min()) <= 200
    # The 100% preview is fully opaque, so it cannot equal the 70% one.
    assert not np.array_equal(opaque, blended)

def test_imported_font_sizes_land_on_the_6px_grid(tmp_path: Path) -> None:
    store = fixture_page(tmp_path)
    result = store.prepare_import("01", Embed3ImportRequest(fontId=font_id()))
    entry = result.entries[0]
    assert entry.basic.fontSize % 6 == 0
    assert entry.analyzed is not None and entry.analyzed.fontSize % 6 == 0
    # Snapping down never grows fitted text, so the box fit stays valid.
    assert smart.snap_font_size(40) == 36
    assert smart.snap_font_size(42) == 42
    assert smart.snap_font_size(5) == 5
    assert smart.snap_font_size(4) == 4
