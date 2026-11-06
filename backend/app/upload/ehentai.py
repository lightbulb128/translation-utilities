"""E-Hentai gallery handoff: create an unpublished gallery and upload into it.

E-Hentai has no public upload API.  The real flow is a sequence of forms on
``upld.e-hentai.org``: the new-gallery form creates the gallery and takes the
first batch, later batches are appended from the manage page, and publishing is
a separate confirmation.  We create the unpublished gallery, upload every page,
sort it naturally, and leave the manage page open for the user to fill the
metadata and publish.
"""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ..jobs import Job, JobCancelled
from . import credentials
from .base import AuthResult, DraftResult, PlatformError, UploadedImage
from .browser import PROFILE_ROOT, BrowserManager, browser_manager

UPLD = "https://upld.e-hentai.org"
MANAGE_URL = f"{UPLD}/manage"
NEW_GALLERY_URL = f"{UPLD}/managegallery?act=new"
PROFILE = PROFILE_ROOT / "ehentai"
MAX_IMAGES = 2000
MAX_BATCH_FILES = 50
MAX_BATCH_BYTES = 200 * 1024 * 1024
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
SIZE_LIMITS_MB = {".jpg": 20, ".jpeg": 20, ".png": 50, ".gif": 10, ".webp": 20}

# Values used by the gallery form's #category select.
CATEGORIES: dict[str, tuple[str, str]] = {
    "misc": ("1", "Misc"),
    "doujinshi": ("2", "Doujinshi"),
    "manga": ("3", "Manga"),
    "artistcg": ("4", "Artist CG"),
    "gamecg": ("5", "Game CG"),
    "imageset": ("6", "Image Set"),
    "cosplay": ("7", "Cosplay"),
    "asianporn": ("8", "Asian Porn"),
    "nonh": ("9", "Non-H"),
    "western": ("10", "Western"),
}
DEFAULT_CATEGORY = "doujinshi"
# Tag id for ``language:chinese`` in the new-gallery form.  The pages produced
# by this pipeline are Chinese translations; the user can change it later.
CHINESE_LANGTAG = "3437"

LOGIN_MESSAGE = (
    "E-Hentai login required: log in in the opened Chrome window "
    "(the page it shows), then try again."
)
LOGIN_HINT = (
    "The first run opens Chrome. Log in once (the manage page redirects to "
    "E-Hentai's login form); the profile is stored in .state/browsers/ehentai "
    "and reused next time. If the login page blocks the handoff browser, paste "
    "the Cookie header from your logged-in Chrome into the cookie fallback."
)
COOKIE_DOMAIN = ".e-hentai.org"


def stored_cookie() -> str:
    creds = credentials.load("ehentai")
    return creds.cookie if creds else ""


def category_id(category: str) -> str:
    key = (category or DEFAULT_CATEGORY).strip().lower().replace(" ", "").replace("-", "")
    if key.isdigit():
        for value, _ in CATEGORIES.values():
            if value == key:
                return key
        raise PlatformError(f"unknown E-Hentai category: {category}", fatal=True)
    if key not in CATEGORIES:
        raise PlatformError(f"unknown E-Hentai category: {category}", fatal=True)
    return CATEGORIES[key][0]


def validate_paths(paths: list[Path]) -> None:
    if not paths:
        raise PlatformError("no images selected", fatal=True)
    if len(paths) > MAX_IMAGES:
        raise PlatformError(
            f"E-Hentai supports at most {MAX_IMAGES} images per gallery", fatal=True
        )
    unsupported = [
        path.name for path in paths if path.suffix.lower() not in SUPPORTED_EXTENSIONS
    ]
    if unsupported:
        raise PlatformError(
            "E-Hentai accepts JPG, PNG, GIF and WebP; unsupported: "
            + ", ".join(unsupported[:5]),
            fatal=True,
        )
    for path in paths:
        limit_mb = SIZE_LIMITS_MB[path.suffix.lower()]
        size = path.stat().st_size
        if size > limit_mb * 1024 * 1024:
            raise PlatformError(
                f"{path.name} is {size / 1024 / 1024:.1f} MB; E-Hentai allows at "
                f"most {limit_mb} MB per {path.suffix.lstrip('.').upper()} file",
                fatal=True,
            )


def split_batches(
    paths: list[Path],
    *,
    max_files: int = MAX_BATCH_FILES,
    max_bytes: int = MAX_BATCH_BYTES,
) -> list[list[Path]]:
    batches: list[list[Path]] = []
    current: list[Path] = []
    size = 0
    for path in paths:
        file_size = path.stat().st_size
        if current and (len(current) >= max_files or size + file_size > max_bytes):
            batches.append(current)
            current = []
            size = 0
        current.append(path)
        size += file_size
    if current:
        batches.append(current)
    return batches


def ehentai_login_required(page) -> bool:
    """The manage page shows a New Gallery link only for a logged-in user."""
    try:
        return page.locator('a[href*="managegallery?act=new"]').count() == 0
    except Exception:  # noqa: BLE001 - a broken page is treated as logged out
        return True


def gallery_pages(page) -> list[str]:
    """Filenames of the gallery cells, in the current page order."""
    return page.evaluate(
        """() => [...document.querySelectorAll('input[id^="pagesel_"]')]
            .map(e => [parseInt(e.value), (document.getElementById('cell_' + e.id.slice(8)) || {}).innerText || ''])
            .filter(x => x[0] > 0).sort((a, b) => a[0] - b[0]).map(x => x[1])"""
    )


def _cell_name(cell: str) -> str:
    lines = [line.strip() for line in cell.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _name_key(name: str) -> str:
    """E-Hentai replaces punctuation with underscores in the manage list."""
    return re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower()


def _ensure_tos(page) -> None:
    try:
        tos = page.locator("#tos")
        if tos.count() and not tos.is_checked():
            tos.check()
    except Exception:  # noqa: BLE001 - older forms may not have the checkbox
        pass


def _select_if_present(page, selector: str, value: str) -> None:
    try:
        if page.locator(selector).count():
            page.select_option(selector, value)
    except Exception:  # noqa: BLE001 - keep metadata optional
        pass


def _set_checked(page, selector: str, checked: bool) -> None:
    try:
        box = page.locator(selector)
        if box.count() and box.is_checked() != checked:
            box.set_checked(checked)
    except Exception:  # noqa: BLE001 - keep metadata optional
        pass


def _set_files(page, paths: list[Path]) -> None:
    page.wait_for_selector("#uploadfiles", state="attached", timeout=30_000)
    page.set_input_files("#uploadfiles", [str(path) for path in paths])
    page.wait_for_timeout(500)
    try:
        page.wait_for_function(
            "() => { const b = document.querySelector('#uploadbutton'); return !b || !b.disabled; }",
            timeout=10_000,
        )
    except Exception:  # noqa: BLE001 - the button may never be disabled
        pass


def _upload_timeout_ms(count: int) -> int:
    # Large batches take minutes; give each file a generous allowance.
    return max(180_000, min(45 * 60_000, 120_000 + count * 15_000))


def _submit_batch(page, paths: list[Path]) -> None:
    _set_files(page, paths)
    try:
        with page.expect_navigation(timeout=_upload_timeout_ms(len(paths))):
            page.click("#uploadbutton", no_wait_after=True)
    except Exception as exc:  # noqa: BLE001 - surfaced with page context
        raise PlatformError(
            f"E-Hentai upload did not finish (page: {page.url}): "
            f"{type(exc).__name__}: {exc}",
            fatal=True,
        ) from exc
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(750)


def _extract_ulgid(page) -> str | None:
    match = re.search(r"ulgid=(\d+)", page.url)
    if match:
        return match.group(1)
    try:
        action = page.get_attribute("#uploadform", "action") or ""
    except Exception:  # noqa: BLE001
        action = ""
    match = re.search(r"ulgid=(\d+)", action)
    if match:
        return match.group(1)
    try:
        match = re.search(r"ulgid=(\d+)", page.content())
    except Exception:  # noqa: BLE001
        match = None
    return match.group(1) if match else None


def _page_excerpt(page, limit: int = 400) -> str:
    try:
        return " ".join(page.inner_text("body").split())[:limit]
    except Exception:  # noqa: BLE001
        return ""


def upload_ehentai(
    page,
    paths: list[Path],
    *,
    title: str,
    category: str = DEFAULT_CATEGORY,
    job: Job | None = None,
) -> dict:
    try:
        return _upload_ehentai(
            page, paths, title=title, category=category, job=job
        )
    except (JobCancelled, PlatformError):
        raise
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI
        raise PlatformError(
            f"E-Hentai browser automation failed (page: {page.url}): "
            f"{type(exc).__name__}: {exc}. {_page_excerpt(page)}"
        ) from exc


def _upload_ehentai(
    page,
    paths: list[Path],
    *,
    title: str,
    category: str = DEFAULT_CATEGORY,
    job: Job | None = None,
) -> dict:
    title = (title or "").strip()
    if not title:
        raise PlatformError("E-Hentai needs a gallery title", fatal=True)
    if len(title) > 200:
        raise PlatformError(
            "E-Hentai gallery titles are limited to 200 characters", fatal=True
        )
    category = category_id(category)
    validate_paths(paths)
    batches = split_batches(paths)
    total = len(paths)

    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(MANAGE_URL, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(2000)
    if ehentai_login_required(page):
        raise PlatformError(LOGIN_MESSAGE, fatal=True)

    ulgid: str | None = None
    done = 0
    for index, batch in enumerate(batches):
        if job is not None:
            job.check_cancelled()
            job.progress(done, total, f"uploading {len(batch)} image(s)")
        if index == 0:
            page.goto(NEW_GALLERY_URL, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(1000)
            if ehentai_login_required(page):
                raise PlatformError(LOGIN_MESSAGE, fatal=True)
            page.fill("#gname_en", title)
            _select_if_present(page, "#category", category)
            # Defaults for a Chinese scanlation; the manage page can change them.
            _select_if_present(page, "#langtag", CHINESE_LANGTAG)
            _set_checked(page, "#langtype_1", True)
            _set_checked(page, "#langctl", False)
            _set_checked(page, "#aigen", False)
            _ensure_tos(page)
            _submit_batch(page, batch)
            ulgid = _extract_ulgid(page)
            for _ in range(10):
                if ulgid:
                    break
                page.wait_for_timeout(500)
                ulgid = _extract_ulgid(page)
            if not ulgid:
                raise PlatformError(
                    "E-Hentai did not create the gallery. "
                    f"Page: {page.url}. {_page_excerpt(page)}",
                    fatal=True,
                )
        else:
            assert ulgid is not None
            page.goto(
                f"{UPLD}/managegallery?ulgid={ulgid}",
                wait_until="domcontentloaded",
                timeout=60_000,
            )
            page.wait_for_timeout(500)
            _ensure_tos(page)
            _submit_batch(page, batch)
        done += len(batch)
        if job is not None:
            job.progress(done, total, f"uploaded {done}/{total} image(s)")
        if index < len(batches) - 1:
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                if job is not None:
                    job.check_cancelled()
                time.sleep(0.2)

    assert ulgid is not None
    manage_url = f"{UPLD}/managegallery?ulgid={ulgid}"
    page.goto(manage_url, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(500)
    _ensure_tos(page)

    if page.locator("#reorder_select").count():
        try:
            page.select_option("#reorder_select", "natural")
            with page.expect_navigation(timeout=120_000):
                page.click("#reorder_auto")
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(500)
        except Exception:  # noqa: BLE001 - verification below reports the order
            pass

    expected = [path.name for path in paths]
    cells = gallery_pages(page)
    cell_names = [_cell_name(cell) for cell in cells]
    cell_keys = {_name_key(name) for name in cell_names}
    missing = [name for name in expected if _name_key(name) not in cell_keys]
    failed: list[dict] = []
    if cells and len(cells) != len(expected):
        failed.append(
            {
                "name": "page count",
                "error": f"E-Hentai lists {len(cells)} pages, {len(expected)} were selected",
            }
        )
    ordered = (
        len(cells) == len(expected)
        and all(
            _name_key(expected[i]) == _name_key(cell_names[i])
            for i in range(len(expected))
        )
    )
    renamed = [
        f"{expected[i]} -> {cell_names[i]}"
        for i in range(min(len(expected), len(cell_names)))
        if expected[i] != cell_names[i]
        and _name_key(expected[i]) == _name_key(cell_names[i])
    ]
    message = (
        f"Created unpublished E-Hentai gallery {ulgid} with {done} image(s). "
        "Fill the title, category and tags, then click Publish in the opened "
        "Chrome window."
    )
    if not cells:
        message += " Could not read the page list; check the manage page."
    elif not ordered:
        message += " Page order or names differ; check the manage page."
    if missing:
        message += f" {len(missing)} selected page name(s) were not matched."
    if renamed:
        message += " E-Hentai sanitized: " + ", ".join(renamed[:3]) + "."

    if job is not None:
        job.progress(total, total, "gallery ready")
    return {
        "handoffUrl": manage_url,
        "message": message,
        "failed": failed,
        "fatal": False,
        "gallery": ulgid,
    }


class EhentaiSession:
    def __init__(self, manager: BrowserManager, cookie: str = "") -> None:
        self._manager = manager
        self._cookie = cookie

    def check_auth(self) -> AuthResult:
        result = self._manager.check(
            PROFILE,
            MANAGE_URL,
            login_probe=ehentai_login_required,
            login_message=LOGIN_MESSAGE,
            cookies=self._cookie,
            cookie_domain=COOKIE_DOMAIN,
        )
        return AuthResult(
            logged_in=bool(result.get("loggedIn")),
            message=result.get("message", ""),
        )

    def upload_images(
        self,
        paths: list[Path],
        *,
        title: str = "",
        category: str = DEFAULT_CATEGORY,
        job: Job | None = None,
    ) -> dict:
        # Validate before opening a browser so bad input fails fast.
        validate_paths(paths)
        title = (title or "").strip()
        if not title:
            raise PlatformError("E-Hentai needs a gallery title", fatal=True)
        if len(title) > 200:
            raise PlatformError(
                "E-Hentai gallery titles are limited to 200 characters", fatal=True
            )
        category_id(category)
        return self._manager.run_page(
            PROFILE,
            lambda page, current: upload_ehentai(
                page,
                paths,
                title=title,
                category=category,
                job=current,
            ),
            job=job,
            cookies=self._cookie,
            cookie_domain=COOKIE_DOMAIN,
        )

    def upload_image(self, path: Path, *, job: Job | None = None) -> UploadedImage:
        raise PlatformError(
            "E-Hentai uses the browser handoff; upload images as a batch",
            fatal=True,
        )

    def create_draft(self, **kwargs) -> DraftResult:
        raise PlatformError(
            "E-Hentai galleries are created in the browser handoff",
            fatal=True,
        )


class EhentaiAdapter:
    id = "ehentai"
    name = "E-Hentai"
    description = (
        "Create an unpublished gallery and upload the images; finish the "
        "metadata and publish there."
    )
    ready = True
    hint = LOGIN_HINT
    mode = "browser"
    auth_mode = "browser"
    max_images = MAX_IMAGES
    max_images_unit = "gallery"
    preferred_folder = None
    handoff_hint = (
        "Fill the gallery title, category and tags, then click Publish in the "
        "opened Chrome window. The utility will not publish for you."
    )

    def __init__(self, manager: BrowserManager | None = None) -> None:
        self._manager = manager or browser_manager

    def validate_credentials(self, cookie: str) -> None:
        return None

    @contextmanager
    def open(self, cookie: str = "", user_agent: str = "") -> Iterator[EhentaiSession]:
        yield EhentaiSession(self._manager, stored_cookie())

    def browser_open(self) -> dict:
        return self._manager.open(PROFILE)

    def browser_check(self) -> dict:
        return self._manager.check(
            PROFILE,
            MANAGE_URL,
            login_probe=ehentai_login_required,
            login_message=LOGIN_MESSAGE,
            cookies=stored_cookie(),
            cookie_domain=COOKIE_DOMAIN,
        )

    def browser_close(self) -> dict:
        return self._manager.close()

    def browser_status(self) -> dict:
        return self._manager.status()
