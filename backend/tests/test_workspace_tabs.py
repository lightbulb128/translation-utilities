from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app import main


def make_workspace(path: Path, name: str) -> Path:
    path.mkdir()
    Image.new("RGB", (30, 45), "white").save(path / name)
    return path


def test_tabs_keep_independent_workspaces_and_recent_list(tmp_path: Path, monkeypatch) -> None:
    state_dir = tmp_path / "state"
    monkeypatch.setattr(main, "STATE_DIR", state_dir)
    monkeypatch.setattr(main, "_RECENT_WORKSPACES", state_dir / "recent-workspaces.json")
    monkeypatch.setattr(main, "LAST_WORKSPACE", state_dir / "workspace.json")
    monkeypatch.setattr(main._jobs, "submit", lambda *args, **kwargs: None)
    monkeypatch.setitem(main._state, "workspaces", {})
    monkeypatch.setitem(main._state, "workspace", None)

    first = make_workspace(tmp_path / "first", "first.png")
    second = make_workspace(tmp_path / "second", "second.png")
    client = TestClient(main.app)

    opened_first = client.post("/api/workspace/open", json={"path": str(first)}, headers={"X-Workspace-Tab": "one"})
    opened_second = client.post("/api/workspace/open", json={"path": str(second)}, headers={"X-Workspace-Tab": "two"})
    assert opened_first.status_code == opened_second.status_code == 200
    assert client.get("/api/workspace", headers={"X-Workspace-Tab": "one"}).json()["root"] == str(first.resolve())
    assert client.get("/api/workspace", headers={"X-Workspace-Tab": "two"}).json()["root"] == str(second.resolve())
    page_id = opened_first.json()["pages"][0]["id"]
    assert client.get(f"/api/pages/{page_id}/preview?size=thumb&tab=one").status_code == 200
    assert {str(first.resolve()), str(second.resolve())} <= set(client.get("/api/workspaces/recent", headers={"X-Workspace-Tab": "one"}).json())

    client.post("/api/workspace/close", headers={"X-Workspace-Tab": "one"})
    assert client.get("/api/workspace", headers={"X-Workspace-Tab": "one"}).status_code == 409
    assert client.get("/api/workspace", headers={"X-Workspace-Tab": "two"}).status_code == 200
