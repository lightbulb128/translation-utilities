"""Inventory and remove only disposable caches owned by the open workspace."""

from __future__ import annotations

import errno
import stat
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from os import stat_result
from pathlib import Path
from collections.abc import Iterator

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .models import CacheUsage, WorkspaceCache

PHASES = ("align", "translate", "embed3", "organize", "upload")
CACHE_PATHS = {
    "align": (("preview",),),
    "translate": (("translate",), ("llm",)),
    "embed3": tuple(("embed-v3", name) for name in ("preview", "selection", "text", "import", "raster")),
    "organize": (),
    "upload": (("upload",),),
}


class CacheBusyError(Exception):
    pass


class CacheActivity:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests = 0
        self._clearing = False

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._clearing or self._requests > 0

    @contextmanager
    def request(self) -> Iterator[None]:
        with self._lock:
            if self._clearing:
                raise CacheBusyError("Workspace cache cleanup is in progress. Try again shortly.")
            self._requests += 1
        try:
            yield
        finally:
            with self._lock:
                self._requests -= 1

    @contextmanager
    def cleanup(self) -> Iterator[None]:
        with self._lock:
            if self._clearing or self._requests:
                raise CacheBusyError("Workspace requests are active. Wait for them to finish and retry.")
            self._clearing = True
        try:
            yield
        finally:
            with self._lock:
                self._clearing = False


class CacheActivityMiddleware:
    def __init__(self, app: ASGIApp, activity: CacheActivity) -> None:
        self.app = app
        self.activity = activity

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not path.startswith("/api/")
            or path in {"/api/workspace/cache", "/api/health"}
            or path.startswith("/api/jobs/")
        ):
            await self.app(scope, receive, send)
            return
        # Keep file responses registered until their final bytes have been sent.
        try:
            with self.activity.request():
                await self.app(scope, receive, send)
        except CacheBusyError as exc:
            await JSONResponse({"detail": str(exc)}, status_code=409)(scope, receive, send)


@dataclass
class CacheFile:
    path: Path
    phase: str
    size: int


def _linked(info: stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _safe_info(root: Path, path: Path) -> stat_result | None:
    relative = path.relative_to(root)
    current = root
    info = root.lstat()
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return None
        if _linked(info):
            return None
    return info


def inventory(root: Path) -> tuple[WorkspaceCache, list[CacheFile], list[Path]]:
    root = root.resolve()
    files: list[CacheFile] = []
    directories: list[Path] = []
    errors: list[str] = []

    def visit(path: Path, phase: str) -> None:
        try:
            info = _safe_info(root, path)
            if info is None:
                return
            if stat.S_ISREG(info.st_mode):
                files.append(CacheFile(path, phase, info.st_size))
            elif stat.S_ISDIR(info.st_mode):
                directories.append(path)
                for child in path.iterdir():
                    visit(child, phase)
        except OSError as exc:
            errors.append(f"Could not inspect {path.relative_to(root)}: {exc.strerror or exc}")

    for phase, paths in CACHE_PATHS.items():
        for parts in paths:
            visit(root.joinpath(".cache", *parts), phase)
    phases = {phase: CacheUsage() for phase in PHASES}
    for item in files:
        phases[item.phase].files += 1
        phases[item.phase].bytes += item.size
    return WorkspaceCache(
        root=str(root),
        phases=phases,
        total=CacheUsage(files=len(files), bytes=sum(item.size for item in files)),
        errors=errors,
    ), files, directories


def clear(root: Path) -> tuple[CacheUsage, WorkspaceCache, list[str]]:
    root = root.resolve()
    summary, files, directories = inventory(root)
    deleted = CacheUsage()
    errors = list(summary.errors)
    for item in files:
        try:
            info = _safe_info(root, item.path)
            if info is None:
                continue
            if not stat.S_ISREG(info.st_mode):
                errors.append(f"Cache file changed during cleanup: {item.path.relative_to(root)}")
                continue
            item.path.unlink()
            deleted.files += 1
            deleted.bytes += info.st_size
        except FileNotFoundError:
            continue
        except OSError as exc:
            errors.append(f"Could not remove {item.path.relative_to(root)}: {exc.strerror or exc}")
    for directory in reversed(directories):
        try:
            info = _safe_info(root, directory)
            if info is not None and stat.S_ISDIR(info.st_mode):
                directory.rmdir()
        except FileNotFoundError:
            continue
        except OSError as exc:
            if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                errors.append(f"Could not remove {directory.relative_to(root)}: {exc.strerror or exc}")
    remaining, _, _ = inventory(root)
    return deleted, remaining, errors
