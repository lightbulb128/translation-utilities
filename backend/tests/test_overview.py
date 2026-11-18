from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.overview import workspace_overview
from app.workspace import Workspace


def write_image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 60), "white").save(path)


def test_overview_reports_phase_inputs(tmp_path: Path) -> None:
    write_image(tmp_path / "scan" / "01.png")
    write_image(tmp_path / "scan" / "02.png")
    workspace = Workspace(tmp_path)
    generated = workspace.transform("01").model_copy(update={"status": "generated"})
    workspace.set_transform("01", generated)

    write_image(tmp_path / "raw" / "01.png")
    (tmp_path / "translate").mkdir()
    (tmp_path / "translate" / "01.json").write_text("{}", encoding="utf-8")
    (tmp_path / "translate" / "_work-context.json").write_text("{}", encoding="utf-8")
    (tmp_path / "embed-v3").mkdir()
    (tmp_path / "embed-v3" / "01.json").write_text("{}", encoding="utf-8")
    write_image(tmp_path / "embed-v3" / "01.png")
    write_image(tmp_path / "final" / "original" / "01.png")
    write_image(tmp_path / "final" / "compressed" / "01.jpg")
    write_image(tmp_path / "final" / "merged" / "01-02.jpg")

    phases = workspace_overview(workspace)["phases"]

    assert phases["align"]["count"] == 2
    assert phases["align"]["ready"] is True
    assert phases["align"]["detail"] == "2 page(s) in scan/ · 1 processed"
    assert phases["translate"]["ready"] is True
    assert phases["translate"]["detail"] == "1 source image(s) · 1 annotated page(s)"
    assert phases["embed3"]["detail"] == "1 source image(s) · 1 document(s) · 1 PNG export(s)"
    assert phases["organize"]["count"] == 1
    assert phases["organize"]["detail"] == (
        "final/original 1 · compressed 1 · censored 0 · merged 1"
    )
    assert phases["upload"]["count"] == 3
    assert phases["upload"]["detail"] == "compressed 1 · merged 1 · original 1"


def test_overview_marks_empty_inputs(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)

    phases = workspace_overview(workspace)["phases"]

    assert phases["align"]["ready"] is False
    assert phases["align"]["detail"] == "No scan images in scan/ or the workspace root."
    assert phases["translate"]["detail"].startswith("No images in raw/")
    assert phases["embed3"]["ready"] is False
    assert phases["organize"]["detail"].startswith("No images in final/")
    assert phases["upload"]["count"] == 0
    assert phases["upload"]["ready"] is False


def test_overview_endpoint_requires_an_open_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(main.app)
    monkeypatch.setitem(main._state, "workspace", None)
    assert client.get("/api/workspace/overview").status_code == 409

    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    response = client.get("/api/workspace/overview")

    assert response.status_code == 200
    payload = response.json()
    assert payload["root"] == str(tmp_path.resolve())
    assert set(payload["phases"]) == {"align", "translate", "embed3", "organize", "upload"}
