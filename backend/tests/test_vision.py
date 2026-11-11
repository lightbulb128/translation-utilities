from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import pytest
from PIL import Image

from app.jobs import Job
from app.models import TranslateBubble
from app.translate import clear_detection, clear_ocr, detect_page_layout, ocr_pages
from app.translate_store import TranslateStore
from app.vision import registry, vision_status
from app.vision.base import LayoutMasks, LayoutRegion, LayoutResult
from app.vision.ocr import infer_direction
from app.vision.reading_order import dedupe_regions, sort_regions


def make_store(tmp_path: Path) -> TranslateStore:
    raw = tmp_path / "raw"
    raw.mkdir()
    Image.new("RGB", (400, 600), "white").save(raw / "01.png")
    return TranslateStore(tmp_path)


def box(x: int, y: int, w: int, h: int, **kwargs) -> LayoutRegion:
    return LayoutRegion(x=x, y=y, w=w, h=h, **kwargs)


class FakeDetector:
    id = "fake-layout"

    def __init__(self, regions: list[LayoutRegion], masks: LayoutMasks | None = None) -> None:
        self.regions = regions
        self.masks = masks
        self.calls = 0

    def detect(self, image: Image.Image) -> LayoutResult:
        self.calls += 1
        return LayoutResult(regions=self.regions, masks=self.masks)


class FakeRecognizer:
    id = "fake-ocr"

    def __init__(self, reader: Callable[[Image.Image], str] = lambda _: "テキスト") -> None:
        self.reader = reader
        self.crops = 0

    def read(self, image: Image.Image) -> str:
        self.crops += 1
        return self.reader(image)


def bubble(bubble_id: str, order: int, text: str = "", **kwargs) -> TranslateBubble:
    return TranslateBubble(
        id=bubble_id,
        box={"x": 10, "y": 10 + order * 40, "w": 60, "h": 30},
        order=order,
        text=text,
        origin=kwargs.pop("origin", "ai"),
        **kwargs,
    )


# ---------------------------------------------------------------- reading order


def test_panels_are_read_in_rows_right_to_left() -> None:
    # Two rows: a top row of two panels and a bottom row of one wide panel.
    regions = [
        box(0, 0, 200, 400, source="panel"),
        box(200, 0, 200, 400, source="panel"),
        box(0, 400, 400, 200, source="panel"),
        box(20, 20, 60, 40, score=0.9),  # left panel, top
        box(220, 20, 60, 40, score=0.9),  # right panel
        box(20, 300, 60, 40, score=0.9),  # left panel, bottom
        box(40, 450, 60, 40, score=0.9),  # bottom row
    ]
    ordered = sort_regions(regions, page_width=400)
    assert [(item.x, item.y) for item in ordered] == [
        (220, 20),
        (20, 20),
        (20, 300),
        (40, 450),
    ]


def test_regions_without_panels_fall_back_to_columns() -> None:
    regions = [box(0, 0, 100, 50), box(0, 80, 100, 50), box(200, 10, 100, 50)]
    ordered = sort_regions(regions, page_width=400)
    assert [(item.x, item.y) for item in ordered] == [(200, 10), (0, 0), (0, 80)]


def test_full_width_box_starts_a_new_slab() -> None:
    regions = [box(0, 0, 400, 40), box(0, 100, 100, 40), box(0, 160, 100, 40)]
    ordered = sort_regions(regions, page_width=400)
    assert [item.y for item in ordered] == [0, 100, 160]


def test_panels_are_not_returned_as_text_regions() -> None:
    regions = [box(0, 0, 400, 600, source="panel"), box(10, 10, 50, 40)]
    ordered = sort_regions(regions, page_width=400)
    assert [item.source for item in ordered] == ["text"]


def test_duplicate_class_predictions_keep_the_best_score() -> None:
    regions = [
        box(0, 0, 100, 100, source="text", score=0.31),
        box(2, 2, 100, 100, source="onomatopoeia", score=0.72),
        box(300, 300, 50, 50, source="text", score=0.4),
    ]
    kept = dedupe_regions(regions)
    assert len(kept) == 2
    assert {item.source for item in kept} == {"onomatopoeia", "text"}
    assert max(item.score for item in kept) == 0.72


def test_direction_comes_from_the_crop_shape() -> None:
    assert infer_direction(40, 200) == "vertical"
    assert infer_direction(400, 40) == "horizontal"
    assert infer_direction(100, 100) == "unknown"


# ---------------------------------------------------------------- registry


def test_vision_status_reports_detectors_and_ocr_models(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(registry, "device", lambda: "cpu")
    monkeypatch.setattr(registry, "model_dir", lambda: tmp_path)
    status = vision_status(models_available=True)
    assert status["device"] == "cpu"
    assert [item["id"] for item in status["detectors"]] == [
        "koharu-layout-rfdetr-seg-2xl-1152",
        "llm",
    ]
    assert [item["id"] for item in status["ocrModels"]] == ["baberu-ocr", "manga-ocr", "llm"]
    assert all(item["available"] for item in status["ocrModels"])
    assert status["detectors"][1]["available"] is True


def test_vision_status_reports_an_unusable_llm_profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(registry, "device", lambda: "cpu")
    monkeypatch.setattr(registry, "model_dir", lambda: tmp_path)
    status = vision_status(models_available=False)
    assert status["detectors"][1]["available"] is False
    assert status["ocrModels"][-1]["available"] is False


# ---------------------------------------------------------------- layout pipeline


def test_layout_detection_creates_regions_in_reading_order(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    detector = FakeDetector(
        [
            box(0, 0, 400, 300, source="panel", score=0.9),
            box(220, 20, 100, 60, kind="inside_bubble", score=0.9),
            box(40, 20, 100, 60, kind="outside_bubble", score=0.9),
            box(40, 160, 100, 60, kind="outside_bubble", source="onomatopoeia", score=0.9),
        ]
    )

    detect_page_layout(store, store.page("01"), detector)

    saved = store.load_document("01")
    assert saved.detected
    assert saved.detectionModel == "fake-layout"
    assert saved.detectionPromptVersion is None
    assert [item.box.model_dump() for item in saved.bubbles] == [
        {"x": 220, "y": 20, "w": 100, "h": 60},
        {"x": 40, "y": 20, "w": 100, "h": 60},
        {"x": 40, "y": 160, "w": 100, "h": 60},
    ]
    assert [item.kind for item in saved.bubbles] == ["inside_bubble", "outside_bubble", "outside_bubble"]
    assert saved.bubbles[0].direction == "horizontal"
    assert all(item.order == index for index, item in enumerate(saved.bubbles))
    assert all(item.text == "" for item in saved.bubbles)


def test_layout_detection_persists_union_masks(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    text = np.zeros((150, 100), dtype=bool)
    text[20:60, 20:80] = True
    bubbles = np.zeros((150, 100), dtype=bool)
    bubbles[10:90, 10:90] = True
    panels = np.ones((150, 100), dtype=bool)
    detector = FakeDetector(
        [box(20, 20, 100, 60, score=0.9)],
        LayoutMasks(width=100, height=150, text=text, bubble=bubbles, panel=panels),
    )

    detect_page_layout(store, store.page("01"), detector)

    saved = store.load_document("01")
    assert set(saved.masks) == {"text", "bubble", "panel"}
    assert saved.masks["text"].width == 100
    assert saved.masks["text"].height == 150
    for kind, asset in saved.masks.items():
        path = tmp_path / "translate" / asset.file
        assert path.is_file(), kind
        assert path.name == f"01.{kind}.png"
        with Image.open(path) as mask:
            assert mask.mode == "1"
    with Image.open(tmp_path / "translate" / saved.masks["text"].file) as mask:
        assert mask.getpixel((30, 30)) == 255
        assert mask.getpixel((5, 5)) == 0


def test_clear_detection_removes_mask_files(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    detect_page_layout(
        store,
        store.page("01"),
        FakeDetector([box(10, 10, 40, 40)], LayoutMasks(width=10, height=10, text=np.ones((10, 10), bool))),
    )
    assert (tmp_path / "translate" / "masks" / "01.text.png").is_file()

    cleared = clear_detection(store, "01")

    assert cleared.masks == {}
    assert not (tmp_path / "translate" / "masks" / "01.text.png").exists()


def test_layout_detection_without_masks_keeps_the_sidecar_clean(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    detect_page_layout(store, store.page("01"), FakeDetector([box(10, 10, 40, 40)]))
    assert store.load_document("01").masks == {}


def test_koharu_instances_stay_associated_through_deduplication_and_reading_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace
    from app.vision.layout import KoharuLayoutDetector

    store = make_store(tmp_path)
    boxes = np.array([
        [25, 50, 180, 400], [220, 50, 375, 400],
        [70, 120, 130, 240], [70, 120, 130, 240], [250, 120, 310, 240],
    ])
    masks = np.zeros((5, 300, 200), dtype=bool)
    for index, (left, top, right, bottom) in enumerate(boxes):
        masks[index, top // 2:bottom // 2, left // 2:right // 2] = True
    predictions = SimpleNamespace(
        xyxy=boxes, mask=masks, class_id=np.array([2, 2, 0, 1, 0]),
        confidence=np.array([0.95, 0.95, 0.9, 0.6, 0.9]),
    )
    model = SimpleNamespace(predict=lambda *args, **kwargs: predictions)
    monkeypatch.setattr(KoharuLayoutDetector, "_ensure_model", lambda self: model)
    detect_page_layout(store, store.page("01"), KoharuLayoutDetector())
    entries = store.load_document("01").bubbles
    assert len(entries) == 2
    assert [entry.box.x for entry in entries] == [250, 70]
    for entry in entries:
        detection = entry.detection
        assert detection is not None
        assert detection.textMask is not None and detection.bubbleMask is not None
        assert detection.source == "text"
        assert detection.textMask.width == 400
        with Image.open(tmp_path / "translate" / detection.textMask.file) as mask:
            assert mask.getpixel((entry.box.x + 10, entry.box.y + 10)) != 0
            assert mask.getpixel((80 if entry.box.x == 250 else 260, 140)) == 0
        with Image.open(tmp_path / "translate" / detection.bubbleMask.file) as mask:
            assert mask.getpixel((entry.box.x + 10, entry.box.y + 10)) != 0
            assert mask.getpixel((80 if entry.box.x == 250 else 260, 140)) == 0


def test_layout_detection_keeps_human_regions_and_clamps_boxes(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [bubble("manual", 0, "手書き", origin="human")]
    store.save_document("01", document)
    detector = FakeDetector([box(390, 590, 40, 40)])

    detect_page_layout(store, store.page("01"), detector)

    saved = store.load_document("01")
    assert {item.id for item in saved.bubbles} >= {"manual"}
    detected = next(item for item in saved.bubbles if item.id != "manual")
    assert detected.box.model_dump() == {"x": 390, "y": 590, "w": 10, "h": 10}


# ---------------------------------------------------------------- OCR pipeline


def test_ocr_page_reads_only_regions_without_text(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        bubble("empty", 0),
        bubble("read", 1, "既存"),
        bubble("edited", 2, "手で直した", edited=True),
    ]
    store.save_document("01", document)
    recognizer = FakeRecognizer(lambda _: "読み取った")

    job = Job("translate-ocr")
    result = ocr_pages(store, ["01"], job, recognizer, skip_existing=True, ocr_model_id=recognizer.id)

    assert result["pages"] == ["01"]
    saved = store.load_document("01")
    by_id = {item.id: item for item in saved.bubbles}
    assert by_id["empty"].text == "読み取った"
    assert by_id["read"].text == "既存"
    assert by_id["edited"].text == "手で直した"
    assert saved.ocrModel == recognizer.id
    assert saved.ocrPromptVersion is None
    assert recognizer.crops == 1
    assert "read 1 region(s)" in job.message


def test_ocr_page_overwrites_ai_text_but_keeps_edits(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [bubble("read", 0, "古い"), bubble("edited", 1, "手で直した", edited=True)]
    store.save_document("01", document)
    recognizer = FakeRecognizer(lambda _: "新しい")

    job = Job("translate-ocr")
    ocr_pages(store, ["01"], job, recognizer, skip_existing=False, ocr_model_id=recognizer.id)

    saved = store.load_document("01")
    by_id = {item.id: item for item in saved.bubbles}
    assert by_id["read"].text == "新しい"
    assert by_id["read"].edited is False
    assert by_id["edited"].text == "手で直した"
    assert recognizer.crops == 1


def test_missing_ocr_includes_empty_edited_boxes_and_whitespace(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        bubble("human", 0, " \n ", origin="human", edited=True),
        bubble("existing", 1, "already read"),
    ]
    store.save_document("01", document)
    recognizer = FakeRecognizer(lambda _: "new OCR")
    ocr_pages(store, ["01"], Job("translate-ocr"), recognizer, skip_existing=True)
    saved = store.load_document("01")
    assert [entry.text for entry in saved.bubbles] == ["new OCR", "already read"]
    assert saved.bubbles[0].origin == "human" and saved.bubbles[0].edited
    assert recognizer.crops == 1


def test_clear_ocr_preserves_regions_translations_and_edit_flags(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [bubble("human", 0, "manual", origin="human", edited=True)]
    document.bubbles[0].translation = "existing translation"
    document.bubbles[0].translationLocked = True
    document.ocrModel = "old-ocr"
    document.ocrPromptVersion = "old-prompt"
    before = document.bubbles[0].model_dump()
    store.save_document("01", document)
    cleared = clear_ocr(store, "01")
    assert cleared.bubbles[0].model_dump() == {**before, "text": ""}
    assert cleared.ocrModel is None and cleared.ocrPromptVersion is None
    assert store.load_document("01").bubbles[0].text == ""
    recognizer = FakeRecognizer(lambda _: "read again")
    ocr_pages(store, ["01"], Job("translate-ocr"), recognizer, skip_existing=True)
    assert store.load_document("01").bubbles[0].text == "read again"


def test_ocr_failure_is_reported_per_page(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [bubble("one", 0)]
    store.save_document("01", document)

    def boom(_: Image.Image) -> str:
        raise RuntimeError("model exploded")

    job = Job("translate-ocr")
    result = ocr_pages(store, ["01"], job, FakeRecognizer(boom), skip_existing=True)

    assert result["failedPageIds"] == ["01"]
    assert job.errors and "model exploded" in job.errors[0]
    assert store.load_document("01").lastError
