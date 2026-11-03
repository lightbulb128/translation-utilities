from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from PIL import Image

from app.main import _state, translate_pages
from app.models import TranslateBubble, TranslateWorkContext
from app.translate_store import EmptyRawDirectoryError, TranslateStore
from app.workspace import Workspace


def write_page(path: Path, size: tuple[int, int] = (120, 180)) -> None:
    Image.new("RGB", size, "white").save(path)


def test_missing_or_empty_raw_directory_raises_empty_error(tmp_path: Path) -> None:
    with pytest.raises(EmptyRawDirectoryError) as missing:
        TranslateStore(tmp_path)
    assert str(missing.value) == ""

    (tmp_path / "raw").mkdir()
    with pytest.raises(EmptyRawDirectoryError) as empty:
        TranslateStore(tmp_path)
    assert str(empty.value) == ""


def test_page_discovery_is_natural_order_and_annotations_round_trip(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_page(raw / "10.png")
    write_page(raw / "2.png")

    store = TranslateStore(tmp_path)
    assert [page.id for page in store.pages] == ["2", "10"]

    page = store.page("2")
    document = store.load_document(page.id)
    document.summary = "A page summary"
    document.bubbles = [
        TranslateBubble.model_validate({
            "id": "bubble-1",
            "box": {"x": 4, "y": 8, "w": 20, "h": 30},
            "kind": "inside_bubble",
            "speaker": "Mio",
            "order": 0,
            "text": "こんにちは",
            "translation": "你好",
        })
    ]
    store.save_document(page.id, document)

    assert (tmp_path / "translate" / "2.json").is_file()
    saved = TranslateStore(tmp_path).load_document("2")
    assert saved.summary == "A page summary"
    assert saved.bubbles[0].translation == "你好"
    page_info = TranslateStore(tmp_path).info().pages[0]
    assert page_info.hasDocument
    assert page_info.bubbleCount == 1


def test_save_rejects_duplicate_ids_and_boxes_outside_source(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_page(raw / "01.png", (100, 100))
    store = TranslateStore(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble.model_validate({
            "id": "same",
            "box": {"x": 0, "y": 0, "w": 10, "h": 10},
            "order": 0,
        }),
        TranslateBubble.model_validate({
            "id": "same",
            "box": {"x": 10, "y": 10, "w": 10, "h": 10},
            "order": 1,
        }),
    ]
    with pytest.raises(ValueError, match="duplicate bubble id"):
        store.save_document("01", document)

    document.bubbles = [
        TranslateBubble.model_validate({
            "id": "outside",
            "box": {"x": 95, "y": 0, "w": 10, "h": 10},
            "order": 0,
        })
    ]
    with pytest.raises(ValueError, match="outside the source image"):
        store.save_document("01", document)


@pytest.mark.parametrize(
    ("legacy_kind", "expected_kind"),
    [
        ("speech", "inside_bubble"),
        ("thought", "inside_bubble"),
        ("narration", "outside_bubble"),
        ("sfx", "outside_bubble"),
        ("sign", "outside_bubble"),
        ("other", "outside_bubble"),
        ("Inside Bubble", "inside_bubble"),
        ("Outside Bubble", "outside_bubble"),
    ],
)
def test_legacy_bubble_types_load_as_inside_or_outside(legacy_kind: str, expected_kind: str) -> None:
    bubble = TranslateBubble.model_validate(
        {
            "id": "legacy",
            "box": {"x": 0, "y": 0, "w": 10, "h": 10},
            "kind": legacy_kind,
            "order": 0,
        }
    )
    assert bubble.kind == expected_kind
    expected_speaker = {"narration": "Narrator", "sfx": "SFX", "sign": "Sign"}.get(legacy_kind, "")
    assert bubble.speaker == expected_speaker


def test_legacy_speaker_is_preserved_when_migrating_type() -> None:
    bubble = TranslateBubble.model_validate(
        {
            "id": "legacy",
            "box": {"x": 0, "y": 0, "w": 10, "h": 10},
            "kind": "speech",
            "order": 0,
            "speaker": "Mio",
        }
    )
    assert bubble.kind == "inside_bubble"
    assert bubble.speaker == "Mio"


def test_work_context_round_trip_and_legacy_characters_are_ignored(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_page(raw / "01.png")
    store = TranslateStore(tmp_path)

    assert store.load_work_context().summary == ""
    store.save_work_context(TranslateWorkContext(summary="The story follows Mio."))
    assert TranslateStore(tmp_path).info().workContext.summary == "The story follows Mio."

    legacy = tmp_path / "translate" / "01.json"
    legacy.parent.mkdir(exist_ok=True)
    legacy.write_text(
        '{"pageId":"01","sourceFile":"01.png","characters":["Mio"],"bubbles":[]}',
        encoding="utf-8",
    )
    document = TranslateStore(tmp_path).load_document("01")
    assert document.model_dump().get("characters") is None


def test_preview_is_scaled_and_invalidated_by_source_change(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    source = raw / "01.png"
    write_page(source, (600, 900))
    store = TranslateStore(tmp_path)
    first = store.ensure_preview("01", "thumb")
    with Image.open(first) as preview:
        assert preview.size == (213, 320)

    write_page(source, (700, 900))
    second_store = TranslateStore(tmp_path)
    second = second_store.ensure_preview("01", "thumb")
    assert second != first
    with Image.open(second) as preview:
        assert preview.size == (249, 320)


def test_detection_preview_caps_long_edge_and_is_cached_per_setting(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_page(raw / "01.png", (4000, 3000))
    store = TranslateStore(tmp_path)

    first = store.ensure_detection_preview("01", 1920, 80)
    again = store.ensure_detection_preview("01", 1920, 80)
    assert first == again
    with Image.open(first) as preview:
        assert preview.size == (1920, 1440)

    smaller = store.ensure_detection_preview("01", 960, 60)
    assert smaller != first
    with Image.open(smaller) as preview:
        assert preview.size == (960, 720)


def test_translate_pages_returns_empty_detail_when_raw_is_unavailable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(_state, "workspace", Workspace(tmp_path))
    with pytest.raises(HTTPException) as error:
        translate_pages()
    assert error.value.status_code == 409
    assert error.value.detail == ""
