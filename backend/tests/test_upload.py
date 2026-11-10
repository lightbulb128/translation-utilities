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
from app.upload.browser import parse_cookie_header
from app.upload.ehentai import (
    NEW_GALLERY_URL,
    UPLD,
    EhentaiAdapter,
    EhentaiSession,
    category_id,
    split_batches,
    upload_ehentai,
    validate_paths,
)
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
    def __init__(self) -> None:
        self.title = ""
        self.category = ""

    def upload_images(
        self,
        paths: list[Path],
        *,
        title: str = "",
        category: str = "",
        job: Job | None = None,
    ) -> dict:
        self.title = title
        self.category = category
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

    def __init__(self) -> None:
        self.session = FakeBrowserSession()

    def open(self, cookie: str = "", user_agent: str = ""):
        return contextlib.nullcontext(self.session)


def test_run_browser_upload_returns_handoff(workspace: Path) -> None:
    adapter = FakeBrowserAdapter()
    result = service.run_browser_upload(
        adapter,
        workspace,
        "final/compressed",
        ["01.jpg", "02.jpg"],
        exclude_censored=True,
        title="My title",
        category="manga",
        job=Job("upload"),
    )
    assert result["mode"] == "browser"
    assert result["handoffUrl"].startswith("https://creator.xiaohongshu.com")
    assert result["uploaded"] == []
    assert "Uploaded 2 image(s)" in result["message"]
    assert adapter.session.title == "My title"
    assert adapter.session.category == "manga"


def test_ehentai_is_a_browser_platform() -> None:
    from app.upload import registry

    platforms = {item["id"]: item for item in registry.list_platforms()}
    eh = platforms["ehentai"]
    assert eh["mode"] == "browser"
    assert eh["authMode"] == "browser"
    assert eh["maxImages"] == 2000
    assert eh["maxImagesUnit"] == "gallery"
    assert eh["preferredFolder"] is None
    assert eh["ready"] is True


def test_ehentai_category_ids() -> None:
    assert category_id("doujinshi") == "2"
    assert category_id("Artist CG") == "4"
    assert category_id("3") == "3"
    with pytest.raises(PlatformError):
        category_id("nope")


def test_ehentai_validates_format_size_and_count(tmp_path: Path) -> None:
    session = EhentaiSession(manager=object())  # type: ignore[arg-type]
    bmp = tmp_path / "page.bmp"
    bmp.write_bytes(b"x")
    with pytest.raises(PlatformError) as unsupported:
        session.upload_images([bmp], title="Title")
    assert "JPG" in str(unsupported.value)

    big = tmp_path / "big.jpg"
    with big.open("wb") as handle:
        handle.truncate(21 * 1024 * 1024)
    with pytest.raises(PlatformError) as oversized:
        session.upload_images([big], title="Title")
    assert "20 MB" in str(oversized.value)

    many = [tmp_path / f"{index}.jpg" for index in range(2001)]
    with pytest.raises(PlatformError) as too_many:
        validate_paths(many)
    assert "2000" in str(too_many.value)


def test_ehentai_requires_a_title(tmp_path: Path) -> None:
    session = EhentaiSession(manager=object())  # type: ignore[arg-type]
    image = tmp_path / "01.jpg"
    make_image(image)
    with pytest.raises(PlatformError) as missing:
        session.upload_images([image], title="")
    assert "title" in str(missing.value).lower()
    with pytest.raises(PlatformError):
        session.upload_images([image], title="x" * 201)


def test_ehentai_split_batches(tmp_path: Path) -> None:
    paths = []
    for index, size in enumerate([6, 6, 6]):
        path = tmp_path / f"{index}.jpg"
        path.write_bytes(b"x" * size)
        paths.append(path)
    assert [len(batch) for batch in split_batches(paths, max_files=2, max_bytes=10**9)] == [
        2,
        1,
    ]
    assert [len(batch) for batch in split_batches(paths, max_files=10, max_bytes=10)] == [
        1,
        1,
        1,
    ]


class FakeLocator:
    def __init__(self, page: "FakePage", selector: str) -> None:
        self.page = page
        self.selector = selector

    def count(self) -> int:
        if 'managegallery?act=new' in self.selector:
            return 1 if self.page.logged_in else 0
        return 1 if self.selector in self.page.known_selectors else 0

    def is_checked(self) -> bool:
        return self.page.checked.get(self.selector, False)

    def check(self) -> None:
        self.page.checked[self.selector] = True

    def set_checked(self, value: bool) -> None:
        self.page.checked[self.selector] = bool(value)


class FakeNavigation:
    def __enter__(self) -> "FakeNavigation":
        return self

    def __exit__(self, *args) -> bool:
        return False


class FakePage:
    known_selectors = {
        "#tos",
        "#langtype_1",
        "#langctl",
        "#aigen",
        "#reorder_select",
        "#gname_en",
        "#category",
        "#langtag",
    }

    def __init__(self) -> None:
        self.url = ""
        self.logged_in = True
        self.checked: dict[str, bool] = {}
        self.filled: dict[str, str] = {}
        self.selected: dict[str, str] = {}
        self.batches: list[list[str]] = []
        self.cells: list[str] = []
        self.reordered = False

    def on(self, event: str, handler) -> None:
        return None

    def goto(self, url: str, **kwargs) -> None:
        self.url = url

    def wait_for_timeout(self, ms: int) -> None:
        return None

    def wait_for_selector(self, selector: str, **kwargs) -> None:
        return None

    def wait_for_function(self, script: str, **kwargs) -> None:
        return None

    def wait_for_load_state(self, state: str) -> None:
        return None

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    def fill(self, selector: str, value: str) -> None:
        self.filled[selector] = value

    def select_option(self, selector: str, value: str) -> None:
        self.selected[selector] = value
        if selector == "#reorder_select":
            self.reordered = value == "natural"

    def set_input_files(self, selector: str, files: list[str]) -> None:
        # E-Hentai replaces punctuation in the manage-page display name.
        names = [Path(item).name.replace("-", "_") for item in files]
        self.batches.append(names)
        self.cells = sorted(set(self.cells + names))

    def click(self, selector: str, **kwargs) -> None:
        if selector == "#uploadbutton" and self.url == NEW_GALLERY_URL:
            self.url = f"{UPLD}/managegallery?ulgid=123"
        elif selector == "#reorder_auto":
            self.cells = sorted(self.cells)

    def expect_navigation(self, timeout: int = 0) -> FakeNavigation:
        return FakeNavigation()

    def get_attribute(self, selector: str, name: str) -> str:
        return ""

    def content(self) -> str:
        return ""

    def evaluate(self, script: str) -> list[str]:
        return self.cells

    def inner_text(self, selector: str) -> str:
        return ""


def test_ehentai_flow_creates_gallery_and_appends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.upload.ehentai.time.sleep", lambda _: None)
    paths = []
    for index in range(50):
        path = tmp_path / f"{index:03}.jpg"
        path.write_bytes(b"x")
        paths.append(path)
    hyphenated = tmp_path / "050-052.jpg"
    hyphenated.write_bytes(b"x")
    paths.append(hyphenated)
    page = FakePage()

    result = upload_ehentai(
        page, paths, title="Test Gallery", category="manga", job=Job("upload")
    )

    assert page.filled["#gname_en"] == "Test Gallery"
    assert page.selected["#category"] == "3"
    assert page.selected["#langtag"] == "3437"
    assert page.checked["#tos"] is True
    assert [len(batch) for batch in page.batches] == [50, 1]
    assert page.reordered is True
    assert result["gallery"] == "123"
    assert result["handoffUrl"].endswith("ulgid=123")
    assert result["failed"] == []
    assert "51 image(s)" in result["message"]
    assert "050-052.jpg -> 050_052.jpg" in result["message"]


def test_ehentai_flow_stops_at_login(tmp_path: Path) -> None:
    image = tmp_path / "01.jpg"
    image.write_bytes(b"x")
    page = FakePage()
    page.logged_in = False

    with pytest.raises(PlatformError) as info:
        upload_ehentai(page, [image], title="Test Gallery")
    assert info.value.fatal is True
    assert "login" in str(info.value).lower()


def test_parse_ehentai_cookie_header() -> None:
    raw = (
        "Cookie: ipb_member_id=1; ipb_pass_hash=abc; "
        "Path=/; Domain=.e-hentai.org; Secure; HttpOnly"
    )
    assert parse_cookie_header(raw) == {
        "ipb_member_id": "1",
        "ipb_pass_hash": "abc",
    }


class FakeCheckManager:
    def __init__(self) -> None:
        self.kwargs: dict = {}

    def check(self, *args, **kwargs) -> dict:
        self.kwargs = kwargs
        return {"loggedIn": True}


def test_ehentai_adapter_injects_stored_cookie(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(credentials, "STATE_DIR", tmp_path / "state")
    credentials.save("ehentai", "ipb_member_id=1; ipb_pass_hash=abc")
    manager = FakeCheckManager()
    result = EhentaiAdapter(manager=manager).browser_check()
    assert result["loggedIn"] is True
    assert manager.kwargs["cookies"] == "ipb_member_id=1; ipb_pass_hash=abc"
    assert manager.kwargs["cookie_domain"] == ".e-hentai.org"


class FakeRunPageManager:
    def __init__(self) -> None:
        self.kwargs: dict = {}

    def run_page(self, profile, work, *, job=None, cookies="", cookie_domain="") -> dict:
        self.kwargs = {
            "job": job,
            "cookies": cookies,
            "cookie_domain": cookie_domain,
        }
        return {
            "handoffUrl": "https://upld.e-hentai.org/managegallery?ulgid=1",
            "message": "ok",
            "failed": [],
            "fatal": False,
        }


def test_ehentai_session_passes_cookie_to_browser(tmp_path: Path) -> None:
    manager = FakeRunPageManager()
    session = EhentaiSession(manager, cookie="ipb_member_id=1")  # type: ignore[arg-type]
    image = tmp_path / "01.jpg"
    make_image(image)
    result = session.upload_images([image], title="Title", category="manga")
    assert result["message"] == "ok"
    assert manager.kwargs["cookies"] == "ipb_member_id=1"
    assert manager.kwargs["cookie_domain"] == ".e-hentai.org"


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
    assert [item["id"] for item in platforms] == ["bilibili", "xiaohongshu", "ehentai"]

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


def test_image_versions_track_file_content(workspace: Path) -> None:
    first = selection.list_images(workspace, "final/compressed", True)
    versions = {image["name"]: image["version"] for image in first["images"]}
    assert all(versions.values())

    # The thumbnail URL carries this version, so recompressing a page must change it.
    make_image(workspace / "final" / "compressed" / "01.jpg", color=(10, 20, 30))
    second = selection.list_images(workspace, "final/compressed", True)
    updated = {image["name"]: image["version"] for image in second["images"]}
    assert updated["01.jpg"] != versions["01.jpg"]
    assert updated["02.jpg"] == versions["02.jpg"]
