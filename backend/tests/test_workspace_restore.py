from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.models import OpenRequest


@pytest.fixture
def last_workspace_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the app's state file at a temp dir and silence preview warming."""
    state_dir = tmp_path / "state"
    last = state_dir / "workspace.json"
    monkeypatch.setattr(main, "STATE_DIR", state_dir)
    monkeypatch.setattr(main, "LAST_WORKSPACE", last)
    monkeypatch.setattr(main, "_RECENT_WORKSPACES", state_dir / "recent-workspaces.json")
    monkeypatch.setattr(main._jobs, "submit", lambda *args, **kwargs: None)
    monkeypatch.setitem(main._state, "workspace", None)
    monkeypatch.setitem(main._state, "workspaces", {})
    return last


def make_workspace(path: Path) -> Path:
    path.mkdir(parents=True)
    Image.new("RGB", (40, 60), "white").save(path / "001.png")
    return path


def test_opened_workspace_is_remembered_and_restored(
    last_workspace_file: Path, tmp_path: Path
) -> None:
    root = make_workspace(tmp_path / "volume-01")

    main.open_workspace(OpenRequest(path=str(root)))
    assert json.loads(last_workspace_file.read_text(encoding="utf-8")) == {"root": str(root.resolve())}

    # Simulate a server restart: empty memory, then the startup restore.
    main._state["workspace"] = None
    main._restore_workspace()
    current = main._state["workspace"]
    assert isinstance(current, main.Workspace)
    assert current.root == root.resolve()
    assert [page.name for page in current.pages] == ["001.png"]


def test_restore_stays_closed_without_a_usable_record(
    last_workspace_file: Path, tmp_path: Path
) -> None:
    main._restore_workspace()
    assert main._state["workspace"] is None

    last_workspace_file.parent.mkdir(parents=True)
    last_workspace_file.write_text("not json", encoding="utf-8")
    main._restore_workspace()
    assert main._state["workspace"] is None

    last_workspace_file.write_text(
        json.dumps({"root": str(tmp_path / "gone")}), encoding="utf-8"
    )
    main._restore_workspace()
    assert main._state["workspace"] is None


def test_closing_the_workspace_forgets_it(last_workspace_file: Path, tmp_path: Path) -> None:
    main._activate(main.Workspace(make_workspace(tmp_path / "volume-02")))
    assert last_workspace_file.is_file()

    main.close_workspace()
    assert not last_workspace_file.exists()
    main._restore_workspace()
    assert main._state["workspace"] is None
