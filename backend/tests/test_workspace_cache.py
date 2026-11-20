from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main, workspace_cache
from app.embed3 import render
from app.embed3 import store as embed_store
from app.jobs import Jobs
from app.models import Embed3TextLayer
from app.workspace import Workspace


def write(root: Path, relative: str, content: bytes = b"cache") -> Path:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def test_inventory_counts_owned_caches_without_creating_directories(tmp_path: Path) -> None:
    summary, _, _ = workspace_cache.inventory(tmp_path)
    assert summary.total.files == summary.total.bytes == 0
    assert list(tmp_path.iterdir()) == []
    expected: dict[str, tuple[int, int]] = {}
    for phase, paths in workspace_cache.CACHE_PATHS.items():
        expected[phase] = (len(paths) * 2, len(paths) * 8)
        for parts in paths:
            directory = Path(".cache").joinpath(*parts)
            write(tmp_path, str(directory / "a.bin"), b"123")
            write(tmp_path, str(directory / "nested" / "stats.json"), b"12345")
    write(tmp_path, ".cache/unknown/data.bin")
    summary, files, _ = workspace_cache.inventory(tmp_path)
    assert {phase: (usage.files, usage.bytes) for phase, usage in summary.phases.items()} == expected
    assert summary.total.files == len(files) == 18
    assert summary.total.bytes == 72
    assert not summary.errors


def test_clear_preserves_documents_assets_shared_cache_and_other_workspaces(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    protected = [
        "cut/project.json", "cut/01.png", "cut/_align.json", "scan/01.png", "raw/01.png",
        "translate/01.json", "translate/masks/01.text.png", "translate/_work-context.json",
        "embed-v3/01.json", "embed-v3/01.png", "embed-v3/masks/a.png", "embed-v3/patches/a.png",
        "final/original/01.png", ".state/cache/embed-v3/fonts/fonts.json",
        ".state/upload/test.json", ".state/workspace.json", ".models/model.bin",
        ".cache/unknown/keep", ".cache/embed-v3/fonts/keep", ".cache/embed-v3/samples/keep",
    ]
    before = {write(root, path): b"keep" for path in protected}
    for path in before:
        path.write_bytes(b"keep")
    other = write(tmp_path, "other/.cache/preview/01.jpg", b"other")
    for paths in workspace_cache.CACHE_PATHS.values():
        for parts in paths:
            write(root, str(Path(".cache").joinpath(*parts, "data")), b"1234")

    deleted, remaining, errors = workspace_cache.clear(root)

    assert deleted.files == 9 and deleted.bytes == 36
    assert remaining.total.files == remaining.total.bytes == 0
    assert not errors and not remaining.errors
    assert {path: path.read_bytes() for path in before} == before
    assert other.read_bytes() == b"other"
    assert not (root / ".cache" / "embed-v3" / "text").exists()
    assert workspace_cache.clear(root)[0].files == 0


def test_partial_deletion_reports_error_and_actual_remaining_usage(tmp_path: Path, monkeypatch) -> None:
    denied = write(tmp_path, ".cache/preview/denied.jpg", b"123")
    write(tmp_path, ".cache/upload/ok.jpg", b"12345")
    unlink = Path.unlink

    def fail_one(path: Path, *args, **kwargs):
        if path == denied:
            raise PermissionError(13, "Access denied", str(path))
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_one)
    deleted, remaining, errors = workspace_cache.clear(tmp_path)
    assert deleted.files == 1 and deleted.bytes == 5
    assert remaining.total.files == 1 and remaining.total.bytes == 3
    assert any("denied.jpg" in error and "Access denied" in error for error in errors)


def test_inventory_errors_are_not_reported_as_empty_success(tmp_path: Path, monkeypatch) -> None:
    directory = tmp_path / ".cache" / "preview"
    write(tmp_path, ".cache/preview/01.jpg")
    iterdir = Path.iterdir

    def fail_one(path: Path):
        if path == directory:
            raise PermissionError(13, "Access denied", str(path))
        return iterdir(path)

    monkeypatch.setattr(Path, "iterdir", fail_one)
    summary, _, _ = workspace_cache.inventory(tmp_path)
    assert summary.errors and "Access denied" in summary.errors[0]


@pytest.mark.parametrize("relative", [".cache", ".cache/preview", ".cache/embed-v3/text/linked"])
@pytest.mark.skipif(os.name != "nt", reason="Windows junction coverage")
def test_junctions_are_never_counted_or_followed(tmp_path: Path, relative: str) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    protected = write(external, "keep.bin", b"keep")
    junction = root / relative
    junction.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(external)],
        check=True, capture_output=True,
    )
    try:
        summary, _, _ = workspace_cache.inventory(root)
        assert summary.total.files == 0
        deleted, _, errors = workspace_cache.clear(root)
        assert deleted.files == 0
        assert protected.read_bytes() == b"keep"
        assert junction.is_dir()
        assert not errors
    finally:
        junction.rmdir()


def test_clear_workspace_memory_only_clears_the_selected_workspace(tmp_path: Path, monkeypatch) -> None:
    key = (str(tmp_path), "01")
    other = (str(tmp_path / "other"), "01")
    pixels = np.zeros((1, 1), dtype=np.uint8)
    monkeypatch.setattr(embed_store, "_composite_cache", {key: ("x", pixels), other: ("x", pixels)})
    monkeypatch.setattr(embed_store, "_selection_cache", {key: ("x", [], pixels), other: ("x", [], pixels)})
    embed_store.clear_workspace_memory(tmp_path)
    assert set(embed_store._composite_cache) == {other}
    assert set(embed_store._selection_cache) == {other}


def test_text_renders_regenerate_and_export_identically_after_cleanup(tmp_path: Path) -> None:
    font = embed_store.registry.default_font()
    if font is None:
        pytest.skip("No installed font available")
    raw = tmp_path / "raw"
    raw.mkdir()
    Image.new("L", (240, 240), 255).save(raw / "01.png")
    store = embed_store.Embed3Store(tmp_path)
    document = store.load_document("01")
    document.texts = [Embed3TextLayer(
        id="text", fontId=font.id, text="你好", fontSize=24,
        anchorX=120, y=50, accepted=True,
    )]
    store.save_document("01", document)
    render.export_page(store, "01")
    exported = store.export_path("01").read_bytes()
    saved = store.document_path("01").read_bytes()

    deleted, remaining, errors = workspace_cache.clear(tmp_path)

    assert deleted.files > 0 and not errors and remaining.total.files == 0
    assert store.document_path("01").read_bytes() == saved
    assert store.load_document("01").texts[0].needRender
    render.export_page(store, "01")
    assert store.export_path("01").read_bytes() == exported
    assert not store.load_document("01").texts[0].needRender


def test_activity_tracks_the_entire_streaming_response() -> None:
    activity = workspace_cache.CacheActivity()

    async def app(scope, receive, send):
        assert activity.busy
        await send({"type": "http.response.start", "status": 200, "headers": []})
        with pytest.raises(workspace_cache.CacheBusyError):
            with activity.cleanup():
                pass
        await send({"type": "http.response.body", "body": b"data"})
        assert activity.busy

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        pass

    middleware = workspace_cache.CacheActivityMiddleware(app, activity)
    asyncio.run(middleware({"type": "http", "path": "/api/pages/01/preview"}, receive, send))
    assert not activity.busy


def test_job_activity_survives_history_eviction() -> None:
    jobs = Jobs(workers=1)
    release = threading.Event()
    try:
        first = jobs.submit("previews", lambda job: release.wait(5))
        for _ in range(41):
            jobs.submit("queued", lambda job: None)
        assert jobs.get(first.id) is None
        assert jobs.has_active()
    finally:
        release.set()
        jobs._pool.shutdown(wait=True)
    assert not jobs.has_active()


def test_failed_job_submission_does_not_leave_activity_stuck(monkeypatch) -> None:
    jobs = Jobs()

    def fail(*args):
        raise RuntimeError("Executor stopped")

    monkeypatch.setattr(jobs._pool, "submit", fail)
    try:
        with pytest.raises(RuntimeError, match="Executor stopped"):
            jobs.submit("previews", lambda job: None)
        assert not jobs.has_active()
    finally:
        jobs._pool.shutdown(wait=True)


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(main, "_cache_activity", workspace_cache.CacheActivity())
    main.app.middleware_stack = None
    for middleware in main.app.user_middleware:
        if middleware.cls is workspace_cache.CacheActivityMiddleware:
            monkeypatch.setitem(middleware.kwargs, "activity", main._cache_activity)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    jobs = Jobs(workers=1)
    monkeypatch.setattr(main, "_jobs", jobs)
    yield TestClient(main.app)
    jobs._pool.shutdown(wait=True)
    main.app.middleware_stack = None


def test_cache_api_requires_workspace_and_rejects_stale_root(client, tmp_path: Path, monkeypatch) -> None:
    cached = write(tmp_path, ".cache/preview/01.jpg")
    assert client.get("/api/workspace/cache").json()["total"] == {"files": 1, "bytes": 5}
    response = client.post("/api/workspace/cache", json={"root": str(tmp_path / "other")})
    assert response.status_code == 409 and cached.exists()
    assert client.post("/api/workspace/cache", json={}).status_code == 422
    monkeypatch.setitem(main._state, "workspace", None)
    assert client.get("/api/workspace/cache").status_code == 409
    assert client.post("/api/workspace/cache", json={"root": str(tmp_path)}).status_code == 409


def test_cache_api_clears_and_reports_actual_totals(client, tmp_path: Path) -> None:
    write(tmp_path, ".cache/llm/response.json", b"response")
    write(tmp_path, ".cache/embed-v3/import/proposal.json", b"proposal")
    response = client.post("/api/workspace/cache", json={"root": str(tmp_path)})
    assert response.status_code == 200
    payload = response.json()
    assert payload["deleted"] == {"files": 2, "bytes": 16}
    assert payload["remaining"]["total"] == {"files": 0, "bytes": 0}
    assert payload["errors"] == []


def test_cache_api_reports_partial_failure(client, tmp_path: Path, monkeypatch) -> None:
    write(tmp_path, ".cache/upload/01.jpg", b"123")
    unlink = Path.unlink

    def fail(path: Path, *args, **kwargs):
        if path.name == "01.jpg":
            raise PermissionError(13, "Access denied", str(path))
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail)
    payload = client.post("/api/workspace/cache", json={"root": str(tmp_path)}).json()
    assert payload["errors"]
    assert payload["deleted"] == {"files": 0, "bytes": 0}
    assert payload["remaining"]["total"] == {"files": 1, "bytes": 3}


def test_active_jobs_block_clearing_until_they_finish(client, tmp_path: Path) -> None:
    release = threading.Event()
    started = threading.Event()
    finished = threading.Event()

    def work(job):
        started.set()
        assert release.wait(5)
        finished.set()

    main._jobs.submit("previews", work)
    assert started.wait(5)
    try:
        assert client.get("/api/workspace/cache").json()["busy"] is True
        assert client.post("/api/workspace/cache", json={"root": str(tmp_path)}).status_code == 409
    finally:
        release.set()
    assert finished.wait(5)
    main._jobs._pool.shutdown(wait=True)
    assert not main._jobs.has_active()
    assert client.post("/api/workspace/cache", json={"root": str(tmp_path)}).status_code == 200


def test_requests_and_cleanup_are_mutually_exclusive(client, tmp_path: Path) -> None:
    with main._cache_activity.request():
        assert client.get("/api/workspace/cache").json()["busy"] is True
        assert client.post("/api/workspace/cache", json={"root": str(tmp_path)}).status_code == 409
    with main._cache_activity.cleanup():
        assert client.get("/api/workspace").status_code == 409
        assert client.post("/api/workspace/close").status_code == 409
        assert client.post("/api/workspace/cache", json={"root": str(tmp_path)}).status_code == 409
    assert client.get("/api/workspace").status_code == 200
