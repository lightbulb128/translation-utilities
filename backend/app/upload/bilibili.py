"""Bilibili column (article) upload adapter."""

from __future__ import annotations

import mimetypes
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import httpx

from ..jobs import Job
from .base import AuthResult, DraftResult, PlatformError, UploadedImage

BASE = "https://api.bilibili.com"
NAV = f"{BASE}/x/web-interface/nav"
FINGER = f"{BASE}/x/frontend/finger/spi"
UPLOAD_BFS = f"{BASE}/x/dynamic/feed/draw/upload_bfs"
UPLOAD_COVER = f"{BASE}/x/article/creative/article/upcover"
DRAFT = f"{BASE}/x/article/creative/draft/addupdate"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MEMBER_REFERER = "https://member.bilibili.com/platform/upload/text/new-article"
FATAL_CODES = {-101, -111, -352}


def _normalize_url(url: str) -> str:
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url[len("http://") :]
    return url


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _error(payload: dict) -> PlatformError:
    code = payload.get("code")
    message = payload.get("message") or payload.get("msg") or f"Bilibili error {code}"
    if code == -101:
        message = "Bilibili session expired or not logged in (-101); paste fresh cookies."
    elif code == -111:
        message = "Bilibili CSRF check failed (-111); the bili_jct cookie is stale."
    elif code == -352:
        message = (
            "Bilibili risk control rejected the request (-352); "
            "try again later or use a real browser session."
        )
    return PlatformError(
        message,
        code=code if isinstance(code, int) else None,
        fatal=code in FATAL_CODES,
    )


class BilibiliSession:
    def __init__(self, client: httpx.Client, csrf: str, endpoint: str = "bfs") -> None:
        self._client = client
        self._csrf = csrf
        self._endpoint = endpoint

    def _json(self, response: httpx.Response) -> dict:
        if response.status_code == 412:
            raise PlatformError(
                "Bilibili risk control rejected the request (HTTP 412); try again later.",
                fatal=True,
            )
        if response.status_code >= 400:
            raise PlatformError(
                f"Bilibili HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise PlatformError(
                f"Bilibili returned HTTP {response.status_code}: {response.text[:200]}"
            ) from exc
        if not isinstance(payload, dict):
            raise PlatformError("Bilibili returned an unexpected response")
        return payload

    def check_auth(self) -> AuthResult:
        try:
            response = self._client.get(NAV, params={"build": "0", "mobi_app": "web"})
        except httpx.HTTPError as exc:
            raise PlatformError(f"Bilibili login check failed: {exc}") from exc
        payload = self._json(response)
        if payload.get("code") == 0:
            data = payload.get("data") or {}
            logged_in = bool(data.get("isLogin"))
            return AuthResult(
                logged_in=logged_in,
                user_id=str(data["mid"]) if data.get("mid") is not None else None,
                username=data.get("uname") or None,
                avatar=data.get("face") or None,
                message="" if logged_in else "cookie is valid but the account is not logged in",
            )
        if payload.get("code") == -101:
            return AuthResult(logged_in=False, message="not logged in (-101)")
        raise _error(payload)

    def upload_image(self, path: Path, *, job: Job | None = None) -> UploadedImage:
        if not self._csrf:
            raise PlatformError("missing bili_jct cookie (CSRF token)", fatal=True)
        if self._endpoint == "cover":
            payload = self._upload_with(UPLOAD_COVER, "binary", path, job=job)
        else:
            payload = self._upload_with(UPLOAD_BFS, "file_up", path, job=job)
        data = payload.get("data") or {}
        url = data.get("image_url") or data.get("img_src") or data.get("url")
        if not url:
            raise PlatformError("Bilibili upload returned no image URL")
        return UploadedImage(
            name=path.name,
            url=_normalize_url(str(url)),
            width=_int_or_none(data.get("image_width")),
            height=_int_or_none(data.get("image_height")),
            size=_int_or_none(data.get("img_size") or data.get("size")),
        )

    def _upload_with(
        self, url: str, field: str, path: Path, *, job: Job | None = None
    ) -> dict:
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        form = {"csrf": self._csrf}
        if field == "file_up":
            form.update(biz="new_dyn", category="daily")
        last: PlatformError | None = None
        for attempt in range(3):
            if job is not None:
                job.check_cancelled()
            try:
                with path.open("rb") as handle:
                    response = self._client.post(
                        url,
                        params={"csrf": self._csrf},
                        data=form,
                        files={field: (path.name, handle, content_type)},
                    )
            except httpx.HTTPError as exc:
                last = PlatformError(f"upload transport error: {exc}")
            else:
                if response.status_code == 412:
                    self._json(response)
                if response.status_code == 429:
                    last = PlatformError("Bilibili rate limit (HTTP 429); slow down.")
                elif response.status_code >= 500:
                    last = PlatformError(f"Bilibili HTTP {response.status_code}")
                else:
                    payload = self._json(response)
                    if payload.get("code") == 0:
                        return payload
                    raise _error(payload)
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
        raise last or PlatformError("upload failed")

    def create_draft(
        self,
        *,
        title: str,
        html: str,
        summary: str = "",
        tags: str = "",
        banner_url: str = "",
    ) -> DraftResult:
        if not self._csrf:
            raise PlatformError("missing bili_jct cookie (CSRF token)", fatal=True)
        fields = {
            "title": title[:40],
            "content": html,
            "summary": summary[:100],
            "banner_url": banner_url,
            "words": str(max(1, len(html))),
            "category": "0",
            "list_id": "0",
            "tid": "0",
            "reprint": "0",
            "tags": tags,
            "image_urls": "",
            "origin_image_urls": "",
            "dynamic_intro": summary[:60],
            "media_id": "0",
            "spoiler": "0",
            "original": "1",
            "top_video_bvid": "",
            "save": "0",
            "pgc_id": "0",
            "csrf": self._csrf,
        }
        try:
            response = self._client.post(DRAFT, data=fields)
        except httpx.HTTPError as exc:
            raise PlatformError(f"Bilibili draft request failed: {exc}") from exc
        payload = self._json(response)
        if payload.get("code") != 0:
            raise _error(payload)
        data = payload.get("data") or {}
        aid = data.get("aid")
        if aid is None:
            raise PlatformError("Bilibili draft response has no aid")
        return DraftResult(
            aid=str(aid),
            edit_url=f"https://member.bilibili.com/platform/upload/text/edit?aid={aid}",
        )


class BilibiliAdapter:
    id = "bilibili"
    name = "Bilibili 专栏"
    description = "Upload pages and create a column draft."
    ready = True
    hint = "Paste the Cookie header from a logged-in member.bilibili.com session."
    required_cookies = ("SESSDATA", "bili_jct")

    def __init__(
        self, *, transport: httpx.BaseTransport | None = None, endpoint: str = "bfs"
    ) -> None:
        self._transport = transport
        self._endpoint = endpoint

    def validate_credentials(self, cookie: str) -> None:
        from .credentials import parse_cookie

        cookies = parse_cookie(cookie)
        missing = [name for name in self.required_cookies if not cookies.get(name)]
        if missing:
            raise PlatformError(f"cookie is missing {', '.join(missing)}", fatal=True)

    @contextmanager
    def open(self, cookie: str, user_agent: str = "") -> Iterator[BilibiliSession]:
        from .credentials import parse_cookie

        cookies = parse_cookie(cookie)
        headers = {
            "User-Agent": user_agent or DEFAULT_USER_AGENT,
            "Referer": MEMBER_REFERER,
            "Origin": "https://member.bilibili.com",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        with httpx.Client(
            headers=headers,
            cookies=cookies,
            timeout=httpx.Timeout(120.0, connect=30.0),
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            if "buvid3" not in cookies:
                self._finger(client)
            yield BilibiliSession(client, cookies.get("bili_jct", ""), self._endpoint)

    @staticmethod
    def _finger(client: httpx.Client) -> None:
        try:
            data = (client.get(FINGER).json() or {}).get("data") or {}
        except (httpx.HTTPError, ValueError):
            return
        if isinstance(data, dict):
            if data.get("b_3"):
                client.cookies.set("buvid3", str(data["b_3"]))
            if data.get("b_4"):
                client.cookies.set("buvid4", str(data["b_4"]))
