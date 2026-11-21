from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app import labelplus
from app.models import TranslateBubble
from app.translate_store import TranslateStore


def write_page(path: Path, size: tuple[int, int] = (200, 400)) -> None:
    Image.new("RGB", size, "white").save(path)


def make_store(tmp_path: Path, names: tuple[str, ...] = ("01.png", "02.png")) -> TranslateStore:
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in names:
        write_page(raw / name)
    return TranslateStore(tmp_path)


def test_render_uses_top_center_coordinates_and_reference_layout(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("02")
    document.bubbles = [
        TranslateBubble(
            id="out",
            box={"x": 50, "y": 100, "w": 40, "h": 60},
            order=1,
            kind="outside_bubble",
            translation="第二段\n跨行",
        ),
        TranslateBubble(
            id="in",
            box={"x": 20, "y": 40, "w": 30, "h": 20},
            order=0,
            kind="inside_bubble",
            translation="第一段",
        ),
    ]
    store.save_document("02", document)

    content, stats = labelplus.render(store)

    assert content.startswith(labelplus.HEADER)
    assert content.startswith(f"{labelplus.HEADER}\n>>>>>>>>[02.png]<<<<<<<<\n")
    assert content.splitlines()[:7] == [
        "1,0",
        "-",
        "框内",
        "框外",
        "-",
        "Default Comment",
        "You can edit me",
    ]
    assert ">>>>>>>>[01.png]<<<<<<<<\n" not in content
    assert (
        ">>>>>>>>[02.png]<<<<<<<<\n"
        "----------------[1]----------------[0.175,0.100,1]\n"
        "第一段\n\n"
        "----------------[2]----------------[0.350,0.250,2]\n"
        "第二段\n跨行\n\n"
    ) in content
    assert stats == {"pages": 1, "labels": 2, "untranslated": 0}


def test_top_center_x_uses_half_the_box_width(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png",))
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="wide",
            box={"x": 20, "y": 150, "w": 100, "h": 40},
            order=0,
            translation="中央",
        )
    ]
    store.save_document("01", document)

    content, _ = labelplus.render(store)

    assert "----------------[1]----------------[0.350,0.375,1]" in content
    assert "[0.100,0.375,1]" not in content


def test_render_skips_untranslated_bubbles_and_empty_pages(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png",))
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(id="blank", box={"x": 0, "y": 0, "w": 10, "h": 10}, order=0, translation=""),
        TranslateBubble(
            id="trailing",
            box={"x": 20, "y": 40, "w": 10, "h": 10},
            order=1,
            translation="尾行\n\n",
        ),
    ]
    store.save_document("01", document)

    content, stats = labelplus.render(store)

    assert "[0.025,0.000,1]" not in content
    assert "----------------[1]----------------[0.125,0.100,1]\n尾行\n\n" in content
    assert stats == {"pages": 1, "labels": 1, "untranslated": 1}

    document.bubbles[1].translation = "   "
    store.save_document("01", document)
    content, stats = labelplus.render(store)

    assert ">>>>>>>>[01.png]<<<<<<<<" not in content
    assert content == labelplus.HEADER
    assert stats == {"pages": 0, "labels": 0, "untranslated": 2}


def test_api_refuses_overwrite_until_requested(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import HTTPException

    from app.main import _state, translate_export_labelplus, translate_export_status
    from app.models import LabelPlusExportRequest
    from app.workspace import Workspace

    make_store(tmp_path, ("01.png",))
    monkeypatch.setitem(_state, "workspace", Workspace(tmp_path))
    assert translate_export_status()["exists"] is False
    assert translate_export_status()["copyExists"] is False

    assert translate_export_labelplus(LabelPlusExportRequest())["pages"] == 0
    status = translate_export_status()
    assert status["exists"] is True
    assert status["copyExists"] is True
    assert status["copy"] == str(tmp_path / "raw" / labelplus.FILENAME)

    with pytest.raises(HTTPException) as error:
        translate_export_labelplus(LabelPlusExportRequest())
    assert error.value.status_code == 409

    assert translate_export_labelplus(LabelPlusExportRequest(overwrite=True))["labels"] == 0


def test_export_writes_utf8_bom_crlf_and_refuses_overwrite(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png",))
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(id="only", box={"x": 10, "y": 20, "w": 10, "h": 10}, order=0, translation="行一\n行二"),
    ]
    store.save_document("01", document)

    result = labelplus.export(store)

    target = store.export_path(labelplus.FILENAME)
    copy = tmp_path / "raw" / labelplus.FILENAME
    assert result == {
        "path": str(target),
        "copy": str(copy),
        "pages": 1,
        "labels": 1,
        "untranslated": 0,
    }
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in raw
    assert b"\xe8\xa1\x8c\xe4\xb8\x80\r\n\xe8\xa1\x8c\xe4\xba\x8c" in raw
    assert copy.read_bytes() == raw

    with pytest.raises(FileExistsError, match="already exists"):
        labelplus.export(store)

    assert labelplus.export(store, overwrite=True)["labels"] == 1


def test_export_refuses_when_only_the_raw_copy_exists(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png",))
    copy = tmp_path / "raw" / labelplus.FILENAME
    copy.write_text("stale\n", encoding="utf-8")

    with pytest.raises(FileExistsError) as error:
        labelplus.export(store)

    assert str(error.value) == f"{labelplus.FILENAME} already exists in {tmp_path / 'raw'}"
    assert not store.export_path(labelplus.FILENAME).exists()
    assert copy.read_text(encoding="utf-8") == "stale\n"
    assert labelplus.export(store, overwrite=True)["labels"] == 0
    assert store.export_path(labelplus.FILENAME).is_file()
