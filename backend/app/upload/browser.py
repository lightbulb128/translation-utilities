"""Persistent headed browser for platforms that must use the real publish page."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, TypeVar
from urllib.parse import urlparse

from ..jobs import Job, JobCancelled
from .base import PlatformError

log = logging.getLogger(__name__)
T = TypeVar("T")

ROOT = Path(__file__).resolve().parents[3]
PROFILE_ROOT = ROOT / ".state" / "browsers"
DEFAULT_TIMEOUT_MS = 30_000
UPLOAD_TIMEOUT_MS = 180_000
COOKIE_ATTRIBUTES = {
    "path",
    "domain",
    "expires",
    "max-age",
    "secure",
    "httponly",
    "samesite",
}


def parse_cookie_header(cookie: str) -> dict[str, str]:
    """Parse a Cookie header and drop Set-Cookie attributes."""
    from .credentials import parse_cookie

    return {
        name: value
        for name, value in parse_cookie(cookie).items()
        if name.lower() not in COOKIE_ATTRIBUTES and value
    }


class BrowserManager:
    """Owns one Playwright context on a dedicated thread.

    Playwright's sync API must stay on the thread that created it, so every
    browser command is submitted to a single-worker executor. The context stays
    alive between commands, which is what keeps the handoff window open.
    """

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="browser")
        self._lock = threading.Lock()
        self._playwright = None
        self._context = None
        self._channel = ""
        self._profile = ""

    def _run(self, work: Callable[[], T]) -> T:
        with self._lock:
            return self._pool.submit(work).result()

    def open(self, profile: Path, *, headless: bool = False) -> dict:
        return self._run(lambda: self._open(profile, headless))

    def close(self) -> dict:
        return self._run(self._close)

    def status(self) -> dict:
        return self._run(self._status)

    def check(
        self,
        profile: Path,
        url: str,
        *,
        login_probe: Callable[[object], bool] | None = None,
        login_message: str = "",
        cookies: str = "",
        cookie_domain: str = "",
    ) -> dict:
        return self._run(
            lambda: self._check(
                profile,
                url,
                login_probe,
                login_message,
                cookies,
                cookie_domain,
            )
        )

    def run_page(
        self,
        profile: Path,
        work: Callable[[object, Job | None], dict],
        *,
        job: Job | None = None,
        cookies: str = "",
        cookie_domain: str = "",
    ) -> dict:
        """Run a platform-specific page flow on the browser thread."""
        return self._run(
            lambda: self._run_page(
                profile, work, job, cookies, cookie_domain
            )
        )

    def upload(
        self,
        profile: Path,
        url: str,
        paths: list[Path],
        *,
        job: Job | None = None,
    ) -> dict:
        return self._run(lambda: self._upload(profile, url, paths, job))

    # -- browser thread only -------------------------------------------------

    def _open(self, profile: Path, headless: bool = False) -> dict:
        if self._context is not None:
            try:
                if self._context.pages:
                    return self._status()
            except Exception:  # noqa: BLE001 - treat a dead context as closed
                pass
            self._close()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise PlatformError(
                "playwright is not installed; run "
                "`..\\.venv\\Scripts\\python.exe -m pip install playwright`",
                fatal=True,
            ) from exc

        profile.mkdir(parents=True, exist_ok=True)
        errors: list[str] = []
        for channel in ("chrome", "msedge", None):
            try:
                playwright = sync_playwright().start()
            except Exception as exc:  # noqa: BLE001 - surfaced in the error
                errors.append(f"{channel or 'chromium'} start: {exc}")
                continue
            kwargs = {
                "user_data_dir": str(profile),
                "headless": headless,
                "viewport": {"width": 1440, "height": 1000},
                "locale": "zh-CN",
                "ignore_default_args": ["--enable-automation"],
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if channel:
                kwargs["channel"] = channel
            try:
                context = playwright.chromium.launch_persistent_context(**kwargs)
            except Exception as exc:  # noqa: BLE001 - try the next channel
                errors.append(f"{channel or 'chromium'}: {exc}")
                try:
                    playwright.stop()
                except Exception:  # noqa: BLE001
                    pass
                continue
            self._playwright = playwright
            self._context = context
            self._channel = channel or "chromium"
            self._profile = str(profile)
            log.info("opened %s browser with profile %s", self._channel, profile)
            return self._status()

        raise PlatformError(
            "could not launch Chrome/Edge for the browser handoff; install Chrome "
            "or run `playwright install chromium`. Details: " + " | ".join(errors)[:500],
            fatal=True,
        )

    def _close(self) -> dict:
        context, playwright = self._context, self._playwright
        self._context = None
        self._playwright = None
        self._channel = ""
        self._profile = ""
        if context is not None:
            try:
                context.close()
            except Exception as exc:  # noqa: BLE001
                log.warning("browser context close failed: %s", exc)
        if playwright is not None:
            try:
                playwright.stop()
            except Exception as exc:  # noqa: BLE001
                log.warning("playwright stop failed: %s", exc)
        return {"open": False}

    def _status(self) -> dict:
        pages = [page.url for page in self._context.pages] if self._context else []
        return {
            "open": self._context is not None,
            "channel": self._channel,
            "profile": self._profile,
            "pages": pages,
        }

    def _run_page(
        self,
        profile: Path,
        work: Callable[[object, Job | None], dict],
        job: Job | None,
        cookies: str = "",
        cookie_domain: str = "",
    ) -> dict:
        self._open(profile)
        self._add_cookies(cookies, cookie_domain)
        page = self._fresh_page()
        try:
            return work(page, job)
        finally:
            try:
                page.bring_to_front()
            except Exception:  # noqa: BLE001 - the window may already be closed
                pass

    def _check(
        self,
        profile: Path,
        url: str,
        login_probe: Callable[[object], bool] | None = None,
        login_message: str = "",
        cookies: str = "",
        cookie_domain: str = "",
    ) -> dict:
        self._open(profile)
        self._add_cookies(cookies, cookie_domain)
        page = self._reuse_page(url)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=DEFAULT_TIMEOUT_MS)
            page.wait_for_timeout(2500)
            probe = login_probe or self._login_required
            logged_in = not probe(page)
            page.bring_to_front()
            return {
                "loggedIn": logged_in,
                "username": None,
                "userId": None,
                "avatar": None,
                "message": (
                    ""
                    if logged_in
                    else (
                        login_message
                        or "not logged in; log in in the opened Chrome window"
                    )
                ),
                "browserOpen": True,
            }
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            page.bring_to_front()
            raise PlatformError(f"browser check failed: {type(exc).__name__}: {exc}") from exc

    def _upload(
        self,
        profile: Path,
        url: str,
        paths: list[Path],
        job: Job | None,
    ) -> dict:
        self._open(profile)
        page = self._fresh_page()
        try:
            if job is not None:
                job.progress(0, len(paths), "opening the publish page")
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(2500)
            if self._login_required(page):
                page.bring_to_front()
                raise PlatformError(
                    "Xiaohongshu login required: log in in the opened Chrome window, "
                    "then click Upload again.",
                    fatal=True,
                )

            if job is not None:
                job.check_cancelled()
                job.progress(0, len(paths), "selecting images")
            file_input = self._file_input(page)
            if file_input is None:
                if self._login_required(page):
                    page.bring_to_front()
                    raise PlatformError(
                        "Xiaohongshu login required: log in in the opened Chrome window, "
                        "then click Upload again.",
                        fatal=True,
                    )
                page.get_by_text("上传图文", exact=True).first.click(timeout=5_000)
                file_input = self._file_input(page)
            if file_input is None:
                raise PlatformError(
                    "could not find the Xiaohongshu image upload input; the page may have changed"
                )
            file_input.set_input_files([str(path) for path in paths])

            if job is not None:
                job.progress(max(1, len(paths) // 2), len(paths), "uploading images")
            page.locator(
                'input[placeholder*="填写标题"], input[placeholder*="标题"]'
            ).first.wait_for(state="visible", timeout=UPLOAD_TIMEOUT_MS)
            page.wait_for_function(
                "() => { const t = document.body ? document.body.innerText : ''; "
                "return !t.includes('上传中'); }",
                timeout=UPLOAD_TIMEOUT_MS,
            )
            body = page.inner_text("body")
            if "上传失败" in body:
                raise PlatformError(
                    "Xiaohongshu reported an image upload failure; check the open page "
                    "and retry."
                )
            page.bring_to_front()
            if job is not None:
                job.progress(len(paths), len(paths), "upload complete")
            return {
                "handoffUrl": page.url,
                "message": (
                    f"Uploaded {len(paths)} image(s) into the Xiaohongshu publish page. "
                    "Fill the title/body and click 发布 in the opened Chrome window."
                ),
                "failed": [],
                "fatal": False,
            }
        except JobCancelled:
            page.bring_to_front()
            raise
        except PlatformError:
            page.bring_to_front()
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            page.bring_to_front()
            raise PlatformError(
                f"Xiaohongshu browser automation failed: {type(exc).__name__}: {exc}"
            ) from exc

    def _reuse_page(self, url: str):
        context = self._context
        host = urlparse(url).netloc
        for page in context.pages:
            if page.url in ("", "about:blank") or (host and host in page.url):
                page.set_default_timeout(DEFAULT_TIMEOUT_MS)
                return page
        page = context.new_page()
        page.set_default_timeout(DEFAULT_TIMEOUT_MS)
        return page

    def _add_cookies(self, cookie: str, domain: str) -> None:
        if not cookie or not cookie.strip():
            return
        pairs = parse_cookie_header(cookie)
        if not pairs:
            return
        if not domain:
            raise PlatformError("cookie domain is required", fatal=True)
        if self._context is None:
            raise PlatformError("browser is not open", fatal=True)
        try:
            self._context.add_cookies(
                [
                    {
                        "name": name,
                        "value": value,
                        "domain": domain,
                        "path": "/",
                        "secure": True,
                    }
                    for name, value in pairs.items()
                ]
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            raise PlatformError(
                f"could not import browser cookies: {type(exc).__name__}: {exc}"
            ) from exc

    def _fresh_page(self):
        context = self._context
        for page in list(context.pages):
            try:
                if "creator.xiaohongshu.com/publish" in page.url:
                    page.close()
            except Exception:  # noqa: BLE001
                continue
        page = context.new_page()
        page.set_default_timeout(DEFAULT_TIMEOUT_MS)
        return page

    @staticmethod
    def _file_input(page):
        for selector in (
            'input[type="file"][accept*="image"]',
            'input[type="file"]',
        ):
            locator = page.locator(selector).first
            try:
                locator.wait_for(state="attached", timeout=5_000)
                return locator
            except Exception:  # noqa: BLE001 - try the next selector
                continue
        return None

    @staticmethod
    def _login_required(page) -> bool:
        if "/login" in page.url:
            return True
        for selector in (
            "div[class*='login-box']",
            "text=扫码登录",
            "text=登录后即可",
        ):
            try:
                if page.locator(selector).first.is_visible(timeout=1000):
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False


browser_manager = BrowserManager()
