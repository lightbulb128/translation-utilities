from __future__ import annotations

import contextlib
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import upload_api
from app.jobs import Job, Jobs
from app.upload import credentials, selection, service
from app.upload.base import DraftResult, PlatformError, UploadedImage
from app.upload.bilibili import BilibiliAdapter
from app.upload.xiaohongshu import XiaohongshuSession


def make_image(path: Path, color=(200, 200, 200), size=(24, 32)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "final" / "compressed"
    for name in ["01.jpg", "02.jpg", "32.jpg", "32c.jpg", "01ac.png", "02-04.jpg"]:
        make_image(folder / name)
    return tmp_path


def test_list_folders_and_censored_exclusion(workspace: Path) -> None:
    folders = selection.list_folders(workspace)
    assert [folder["path"] for folder in folders] == ["final/compressed"]
    assert folders[0]["count"] == 6

    listing = selection.list_images(workspace, "final/compressed", True)
    assert {image["name"] for image in listing["images"]} == {
        "01.jpg",
        "02.jpg",
        "32.jpg",
        "32c.jpg",
        "01ac.png",
        "02-04.jpg",
    }
    assert {image["name"] for image in listing["images"] if image["excluded"]} == {
        "01ac.png",
        "32c.jpg",
    }
    assert listing["excludedCount"] == 2
    assert listing["images"][0]["width"] == 24


def test_resolve_selection_rejects_paths_and_censored(workspace: Path) -> None:
    selected = selection.resolve_selection(
        workspace, "final/compressed", ["02.jpg", "32.jpg"], True
    )
    assert [name for name, _ in selected] == ["02.jpg", "32.jpg"]

    with pytest.raises(ValueError):
        selection.resolve_selection(workspace, "final/compressed", ["../scan/01.png"], True)
    with pytest.raises(ValueError):
        selection.resolve_selection(workspace, "final/compressed", ["32c.jpg"], True)
    with pytest.raises(ValueError):
        selection.resolve_selection(workspace, "final/compressed", ["missing.jpg"], True)


def test_thumbnail_is_cached(workspace: Path) -> None:
    first = selection.thumbnail(workspace, "final/compressed/01.jpg", 64)
    assert first.startswith(b"\xff\xd8")
    cache = workspace / ".cache" / "upload"
    assert len(list(cache.glob("*.jpg"))) == 1

    second = selection.thumbnail(workspace, "final/compressed/01.jpg", 64)
    assert second == first
    assert len(list(cache.glob("*.jpg"))) == 1


def test_cookie_parsing_and_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(credentials, "STATE_DIR", tmp_path / "state")
    monkeypatch.delenv("BILIBILI_COOKIE", raising=False)
    monkeypatch.delenv("UPLOAD_BILIBILI_COOKIE", raising=False)

    raw = 'Cookie: SESSDATA=abc%2C123; bili_jct=deadbeef; buvid3="x"'
    cookies = credentials.parse_cookie(raw)
    assert cookies == {"SESSDATA": "abc%2C123", "bili_jct": "deadbeef", "buvid3": "x"}

    credentials.save("bilibili", raw)
    described = credentials.describe("bilibili", ("SESSDATA", "bili_jct"))
    assert described["configured"] is True
    assert described["missing"] == []
    assert described["cookieNames"] == ["SESSDATA", "bili_jct", "buvid3"]
    assert "abc%2C123" not in json.dumps(described)

    credentials.clear("bilibili")
    assert credentials.describe("bilibili", ("SESSDATA",))["configured"] is False


def test_bilibili_check_auth() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/x/web-interface/nav"
        assert request.headers["referer"].startswith("https://member.bilibili.com/")
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "isLogin": True,
                    "mid": 42,
                    "uname": "tester",
                    "face": "https://example.invalid/face.jpg",
                },
            },
        )

    adapter = BilibiliAdapter(transport=httpx.MockTransport(handler))
    with adapter.open("SESSDATA=a; bili_jct=b; buvid3=c") as session:
        auth = session.check_auth()
    assert auth.logged_in is True
    assert auth.user_id == "42"
    assert auth.username == "tester"


def test_bilibili_upload_normalizes_url(tmp_path: Path) -> None:
    image = tmp_path / "01.jpg"
    make_image(image)
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = request.read().decode("latin-1")
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "image_url": "//i0.hdslb.com/bfs/article/x.jpg",
                    "image_width": 10,
                    "image_height": 20,
                    "img_size": 99,
                },
            },
        )

    adapter = BilibiliAdapter(transport=httpx.MockTransport(handler))
    with adapter.open("SESSDATA=a; bili_jct=b; buvid3=c") as session:
        result = session.upload_image(image)

    assert seen["path"] == "/x/dynamic/feed/draw/upload_bfs"
    assert "file_up" in seen["body"]
    assert result.url == "https://i0.hdslb.com/bfs/article/x.jpg"
    assert (result.width, result.height, result.size) == (10, 20, 99)


def test_bilibili_upload_maps_auth_error(tmp_path: Path) -> None:
    image = tmp_path / "01.jpg"
    make_image(image)
    adapter = BilibiliAdapter(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"code": -101, "message": "not logged in"})
        )
    )
    with adapter.open("SESSDATA=a; bili_jct=b; buvid3=c") as session:
        with pytest.raises(PlatformError) as info:
            session.upload_image(image)
    assert info.value.fatal is True
    assert "-101" in str(info.value)
    assert "not logged in" in str(info.value)


def test_bilibili_cover_endpoint(tmp_path: Path) -> None:
    image = tmp_path / "01.jpg"
    make_image(image)
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = request.read().decode("latin-1")
        return httpx.Response(
            200,
            json={"code": 0, "data": {"url": "//i0.hdslb.com/bfs/article/c.jpg", "size": 12}},
        )

    adapter = BilibiliAdapter(transport=httpx.MockTransport(handler), endpoint="cover")
    with adapter.open("SESSDATA=a; bili_jct=b; buvid3=c") as session:
        result = session.upload_image(image)

    assert seen["path"] == "/x/article/creative/article/upcover"
    assert "binary" in seen["body"]
    assert result.url == "https://i0.hdslb.com/bfs/article/c.jpg"


def test_bilibili_requires_login_cookies() -> None:
    adapter = BilibiliAdapter()
    with pytest.raises(PlatformError) as info:
        adapter.validate_credentials("SESSDATA=a")
    assert "bili_jct" in str(info.value)


def test_bilibili_creates_draft() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/x/article/creative/draft/addupdate"
        body = request.read().decode()
        assert "content=" in body
        assert "csrf=b" in body
        return httpx.Response(200, json={"code": 0, "data": {"aid": 123}})

    adapter = BilibiliAdapter(transport=httpx.MockTransport(handler))
    with adapter.open("SESSDATA=a; bili_jct=b; buvid3=c") as session:
        draft = session.create_draft(title="Title", html='<p><img src="https://cdn/x.jpg" /></p>')
    assert draft.aid == "123"
    assert draft.edit_url.endswith("aid=123")


class FakeSession:
    def __init__(self) -> None:
        self.drafts: list[dict] = []

    def upload_image(self, path: Path, *, job: Job | None = None) -> UploadedImage:
        if path.name == "02.jpg":
            raise PlatformError("boom")
        return UploadedImage(name=path.name, url=f"https://cdn.invalid/{path.name}", size=1)

    def create_draft(self, **kwargs) -> DraftResult:
        self.drafts.append(kwargs)
        return DraftResult(aid="7", edit_url="https://edit.invalid/7")


class FakeAdapter:
    id = "fake"
    name = "Fake"
    description = ""
    ready = True
    hint = ""

    def __init__(self) -> None:
        self.session = FakeSession()

    def validate_credentials(self, cookie: str) -> None:
        return None

    def open(self, cookie: str, user_agent: str = ""):
        return contextlib.nullcontext(self.session)


def test_run_upload_keeps_partial_results(workspace: Path) -> None:
    adapter = FakeAdapter()
    result = service.run_upload(
        adapter,
        "cookie",
        "",
        workspace,
        "final/compressed",
        ["01.jpg", "02.jpg", "32.jpg"],
        exclude_censored=True,
        delay_ms=0,
        create_draft=True,
        title="Title",
        cover=None,
        job=Job("upload"),
    )
    assert [image["name"] for image in result["uploaded"]] == ["01.jpg", "32.jpg"]
    assert result["failed"][0]["name"] == "02.jpg"
    assert result["draft"] == {"aid": "7", "editUrl": "https://edit.invalid/7"}
    assert result["html"].count("<img") == 2
    assert result["markdown"].count("![](https://cdn.invalid/") == 2
    assert adapter.session.drafts[0]["html"].count("<img") == 2


def test_xiaohongshu_is_a_browser_platform() -> None:
    from app.upload import registry

    platforms = {item["id"]: item for item in registry.list_platforms()}
    xhs = platforms["xiaohongshu"]
    assert xhs["mode"] == "browser"
    assert xhs["authMode"] == "browser"
    assert xhs["maxImages"] == 18


def test_xiaohongshu_session_rejects_unsupported_and_too_many(tmp_path: Path) -> None:
    session = XiaohongshuSession(manager=object())  # type: ignore[arg-type]
    tiff = tmp_path / "page.tif"
    tiff.write_bytes(b"x")
    with pytest.raises(PlatformError):
        session.upload_images([tiff])
    with pytest.raises(PlatformError):
        session.upload_images([tmp_path / f"{index}.jpg" for index in range(19)])


def test_xiaohongshu_blocks_more_than_18(tmp_path: Path) -> None:
    folder = tmp_path / "final" / "compressed"
    names = [f"{index:02}.jpg" for index in range(1, 20)]
    for name in names:
        make_image(folder / name)

    app = FastAPI()
    app.include_router(
        upload_api.create_router(lambda: SimpleNamespace(root=tmp_path), Jobs(workers=1))
    )
    response = TestClient(app).post(
        "/api/upload/jobs",
        json={"platform": "xiaohongshu", "folder": "final/compressed", "names": names},
    )
    assert response.status_code == 400
    assert "at most 18" in response.json()["detail"]


class FakeBrowserSession:
    def upload_images(self, paths: list[Path], *, job: Job | None = None) -> dict:
        return {
            "handoffUrl": "https://creator.xiaohongshu.com/publish/publish?target=image",
            "message": f"Uploaded {len(paths)} image(s) into the publish page.",
            "failed": [],
            "fatal": False,
        }


class FakeBrowserAdapter:
    id = "xiaohongshu"
    name = "Xiaohongshu"
    mode = "browser"
    max_images = 18

    def open(self, cookie: str = "", user_agent: str = ""):
        return contextlib.nullcontext(FakeBrowserSession())


def test_run_browser_upload_returns_handoff(workspace: Path) -> None:
    result = service.run_browser_upload(
        FakeBrowserAdapter(),
        workspace,
        "final/compressed",
        ["01.jpg", "02.jpg"],
        exclude_censored=True,
        job=Job("upload"),
    )
    assert result["mode"] == "browser"
    assert result["handoffUrl"].startswith("https://creator.xiaohongshu.com")
    assert result["uploaded"] == []
    assert "Uploaded 2 image(s)" in result["message"]


def test_browser_status_routes(tmp_path: Path) -> None:
    app = FastAPI()
    app.include_router(
        upload_api.create_router(lambda: SimpleNamespace(root=tmp_path), Jobs(workers=1))
    )
    client = TestClient(app)

    status = client.get("/api/upload/platforms/xiaohongshu/browser").json()
    assert status["open"] is False
    closed = client.post("/api/upload/platforms/xiaohongshu/browser/close").json()
    assert closed["open"] is False
    assert client.get("/api/upload/platforms/bilibili/browser").status_code == 400


def test_upload_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace: Path) -> None:
    monkeypatch.setattr(credentials, "STATE_DIR", tmp_path / "state")
    monkeypatch.delenv("BILIBILI_COOKIE", raising=False)
    monkeypatch.delenv("UPLOAD_BILIBILI_COOKIE", raising=False)
    credentials.save("bilibili", "SESSDATA=a; bili_jct=b")

    app = FastAPI()
    app.include_router(
        upload_api.create_router(lambda: SimpleNamespace(root=workspace), Jobs(workers=1))
    )
    client = TestClient(app)

    platforms = client.get("/api/upload/platforms").json()
    assert [item["id"] for item in platforms] == ["bilibili", "xiaohongshu", "ehentai", "weibo"]

    status = client.get("/api/upload/platforms/bilibili/credentials").json()
    assert status["configured"] is True
    assert "abc" not in json.dumps(status)

    folders = client.get("/api/upload/folders").json()
    assert folders[0]["path"] == "final/compressed"

    listing = client.get(
        "/api/upload/images", params={"folder": "final/compressed"}
    ).json()
    assert listing["excludedCount"] == 2

    thumb = client.get(
        "/api/upload/image", params={"path": "final/compressed/01.jpg", "size": 64}
    )
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/jpeg"

    empty = client.post(
        "/api/upload/jobs",
        json={"platform": "bilibili", "folder": "final/compressed", "names": []},
    )
    assert empty.status_code == 400

    bad = client.get(
        "/api/upload/images", params={"folder": "../../etc"}
    )
    assert bad.status_code == 409
