"""Batch upload orchestration shared by every platform."""

from __future__ import annotations

import time
from pathlib import Path

from ..jobs import Job
from . import selection
from .base import PlatformAdapter, PlatformError


def _html(images: list[dict]) -> str:
    return "\n".join(f'<p><img src="{image["url"]}" /></p>' for image in images)


def _markdown(images: list[dict]) -> str:
    return "\n".join(f"![]({image['url']})" for image in images)


def _wait(delay_ms: int, job: Job) -> None:
    end = time.monotonic() + delay_ms / 1000
    while time.monotonic() < end:
        job.check_cancelled()
        time.sleep(min(0.2, max(0.0, end - time.monotonic())))


def run_browser_upload(
    adapter: PlatformAdapter,
    root: Path,
    folder: str,
    names: list[str],
    *,
    exclude_censored: bool,
    title: str = "",
    category: str = "",
    job: Job,
) -> dict:
    selected = selection.resolve_selection(root, folder, names, exclude_censored)
    if not selected:
        raise ValueError("no images selected")
    max_images = getattr(adapter, "max_images", None)
    if max_images and len(selected) > max_images:
        unit = getattr(adapter, "max_images_unit", "upload")
        raise ValueError(
            f"{adapter.name} supports at most {max_images} images per {unit}"
        )

    job.progress(0, len(selected), "opening the platform page")
    with adapter.open("", "") as session:
        result = session.upload_images(
            [path for _, path in selected],
            title=title,
            category=category,
            job=job,
        )

    message = result.get("message", "")
    job.message = message
    return {
        "platform": adapter.id,
        "folder": folder,
        "mode": "browser",
        "uploaded": [],
        "failed": result.get("failed", []),
        "html": "",
        "markdown": "",
        "draft": None,
        "handoffUrl": result.get("handoffUrl"),
        "browserOpen": True,
        "message": message,
        "fatal": bool(result.get("fatal")),
    }


def run_upload(
    adapter: PlatformAdapter,
    cookie: str,
    user_agent: str,
    root: Path,
    folder: str,
    names: list[str],
    *,
    exclude_censored: bool,
    delay_ms: int,
    create_draft: bool,
    title: str,
    cover: str | None,
    job: Job,
) -> dict:
    selected = selection.resolve_selection(root, folder, names, exclude_censored)
    if not selected:
        raise ValueError("no images selected")

    total = len(selected) + (1 if cover else 0)
    uploaded: list[dict] = []
    failed: list[dict] = []
    banner_url = ""
    fatal = False
    job.progress(0, total, "connecting")

    with adapter.open(cookie, user_agent) as session:
        if cover:
            job.progress(1, total, cover)
            try:
                result = session.upload_image(selection.resolve_file(root, folder, cover), job=job)
                banner_url = result.url
            except (PlatformError, ValueError) as exc:
                failed.append({"name": cover, "error": str(exc)})
                fatal = isinstance(exc, PlatformError) and exc.fatal

        for index, (name, path) in enumerate(selected, start=1):
            if fatal:
                failed.append({"name": name, "error": "skipped after a fatal error"})
                continue
            job.progress(index - 1 + (1 if cover else 0), total, name)
            try:
                result = session.upload_image(path, job=job)
                uploaded.append(
                    {
                        "name": result.name,
                        "url": result.url,
                        "width": result.width,
                        "height": result.height,
                        "size": result.size,
                    }
                )
            except PlatformError as exc:
                failed.append({"name": name, "error": str(exc)})
                fatal = exc.fatal
            if index < len(selected) and delay_ms > 0:
                _wait(delay_ms, job)

        job.progress(total, total)
        draft = None
        if create_draft and uploaded and not fatal:
            html = _html(uploaded)
            try:
                result = session.create_draft(
                    title=title or folder,
                    html=html,
                    summary=title or folder,
                    banner_url=banner_url,
                )
                draft = {"aid": result.aid, "editUrl": result.edit_url}
            except PlatformError as exc:
                failed.append({"name": "draft", "error": str(exc)})
                fatal = exc.fatal

    message = f"uploaded {len(uploaded)}/{len(selected)} image(s)"
    if failed:
        message += f"; {len(failed)} failed"
    if draft:
        message += f"; draft {draft['aid']} created"
    if fatal:
        job.errors.append(
            f"upload stopped: {failed[-1]['error'] if failed else 'fatal error'}"
        )
    job.message = message
    return {
        "platform": adapter.id,
        "folder": folder,
        "uploaded": uploaded,
        "failed": failed,
        "html": _html(uploaded),
        "markdown": _markdown(uploaded),
        "draft": draft,
        "message": message,
        "fatal": fatal,
    }
