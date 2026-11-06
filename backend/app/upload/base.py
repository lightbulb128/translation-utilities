"""Platform-independent upload interfaces."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..jobs import Job


class PlatformError(Exception):
    """A platform rejected a request; ``fatal`` means stop the batch."""

    def __init__(self, message: str, *, code: int | None = None, fatal: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.fatal = fatal


@dataclass(frozen=True)
class AuthResult:
    logged_in: bool
    user_id: str | None = None
    username: str | None = None
    avatar: str | None = None
    message: str = ""


@dataclass(frozen=True)
class UploadedImage:
    name: str
    url: str
    width: int | None = None
    height: int | None = None
    size: int | None = None


@dataclass(frozen=True)
class DraftResult:
    aid: str
    edit_url: str


class PlatformSession(Protocol):
    def check_auth(self) -> AuthResult: ...

    def upload_image(self, path: Path, *, job: Job | None = None) -> UploadedImage: ...

    def create_draft(
        self,
        *,
        title: str,
        html: str,
        summary: str = "",
        tags: str = "",
        banner_url: str = "",
    ) -> DraftResult: ...


class PlatformAdapter(Protocol):
    id: str
    name: str
    description: str
    ready: bool
    hint: str

    def validate_credentials(self, cookie: str) -> None: ...

    def open(
        self, cookie: str, user_agent: str = ""
    ) -> AbstractContextManager[PlatformSession]: ...
