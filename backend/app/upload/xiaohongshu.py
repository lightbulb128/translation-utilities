"""Xiaohongshu image-note handoff: upload into the real creator page."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ..jobs import Job
from .base import AuthResult, DraftResult, PlatformError, UploadedImage
from .browser import PROFILE_ROOT, BrowserManager, browser_manager

PUBLISH_URL = "https://creator.xiaohongshu.com/publish/publish?from=menu&target=image"
PROFILE = PROFILE_ROOT / "xiaohongshu"
MAX_IMAGES = 18
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


class XiaohongshuSession:
    def __init__(self, manager: BrowserManager) -> None:
        self._manager = manager

    def check_auth(self) -> AuthResult:
        result = self._manager.check(PROFILE, PUBLISH_URL)
        return AuthResult(
            logged_in=bool(result.get("loggedIn")),
            user_id=result.get("userId"),
            username=result.get("username"),
            avatar=result.get("avatar"),
            message=result.get("message", ""),
        )

    def upload_images(
        self,
        paths: list[Path],
        *,
        title: str = "",
        category: str = "",
        job: Job | None = None,
    ) -> dict:
        unsupported = [
            path.name for path in paths if path.suffix.lower() not in SUPPORTED_EXTENSIONS
        ]
        if unsupported:
            raise PlatformError(
                "Xiaohongshu does not accept: " + ", ".join(unsupported)
            )
        if len(paths) > MAX_IMAGES:
            raise PlatformError(
                f"Xiaohongshu supports at most {MAX_IMAGES} images per note"
            )
        return self._manager.upload(PROFILE, PUBLISH_URL, paths, job=job)

    def upload_image(self, path: Path, *, job: Job | None = None) -> UploadedImage:
        raise PlatformError(
            "Xiaohongshu uses the browser handoff; upload images as a batch",
            fatal=True,
        )

    def create_draft(self, **kwargs) -> DraftResult:
        raise PlatformError(
            "Xiaohongshu has no draft API; finish the note in the browser",
            fatal=True,
        )


class XiaohongshuAdapter:
    id = "xiaohongshu"
    name = "Xiaohongshu 图文"
    description = "Upload images into the creator publish page; finish and publish there."
    ready = True
    hint = (
        "A Chrome window opens; log in once with the QR code, then fill the "
        "title/body and click 发布 there."
    )
    mode = "browser"
    auth_mode = "browser"
    max_images = MAX_IMAGES
    max_images_unit = "note"
    preferred_folder = "merged"
    handoff_hint = (
        "Fill the title/body and click 发布 in the opened Chrome window. "
        "The utility will not publish for you."
    )

    def __init__(self, manager: BrowserManager | None = None) -> None:
        self._manager = manager or browser_manager

    def validate_credentials(self, cookie: str) -> None:
        return None

    @contextmanager
    def open(self, cookie: str = "", user_agent: str = "") -> Iterator[XiaohongshuSession]:
        yield XiaohongshuSession(self._manager)

    def browser_open(self) -> dict:
        return self._manager.open(PROFILE)

    def browser_check(self) -> dict:
        return self._manager.check(PROFILE, PUBLISH_URL)

    def browser_close(self) -> dict:
        return self._manager.close()

    def browser_status(self) -> dict:
        return self._manager.status()
