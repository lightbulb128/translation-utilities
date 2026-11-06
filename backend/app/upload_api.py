"""HTTP routes for the upload page."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import APIRouter, HTTPException, Query, Response

from .jobs import Jobs
from .models import (
    UploadAccount,
    UploadCredentialRequest,
    UploadCredentialStatus,
    UploadFolder,
    UploadImageList,
    UploadPlatformInfo,
    UploadStartRequest,
)
from .upload import credentials, registry, selection, service
from .upload.base import PlatformError
from .workspace import Workspace


def create_router(get_workspace: Callable[[], Workspace], jobs: Jobs) -> APIRouter:
    router = APIRouter(prefix="/api/upload", tags=["upload"])

    def adapter_for(platform: str):
        try:
            return registry.get(platform)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"unknown platform: {platform}") from exc

    def required(adapter) -> tuple[str, ...]:
        return getattr(adapter, "required_cookies", ())

    @router.get("/platforms", response_model=list[UploadPlatformInfo])
    def platforms() -> list[dict]:
        return registry.list_platforms()

    @router.get(
        "/platforms/{platform}/credentials", response_model=UploadCredentialStatus
    )
    def credential_status(platform: str) -> dict:
        return credentials.describe(platform, required(adapter_for(platform)))

    @router.put(
        "/platforms/{platform}/credentials", response_model=UploadCredentialStatus
    )
    def save_credentials(platform: str, request: UploadCredentialRequest) -> dict:
        adapter = adapter_for(platform)
        try:
            adapter.validate_credentials(request.cookie)
        except PlatformError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        credentials.save(platform, request.cookie, request.userAgent or "")
        return credentials.describe(platform, required(adapter))

    @router.delete(
        "/platforms/{platform}/credentials", response_model=UploadCredentialStatus
    )
    def clear_credentials(platform: str) -> dict:
        adapter = adapter_for(platform)
        credentials.clear(platform)
        return credentials.describe(platform, required(adapter))

    @router.post("/platforms/{platform}/check", response_model=UploadAccount)
    def check_account(platform: str) -> dict:
        adapter = adapter_for(platform)
        if getattr(adapter, "mode", "api") == "browser":
            try:
                result = adapter.browser_check()
            except PlatformError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            except Exception as exc:  # noqa: BLE001 - browser errors reach the UI
                raise HTTPException(
                    status_code=502, detail=f"{type(exc).__name__}: {exc}"
                ) from exc
            return {
                "loggedIn": bool(result.get("loggedIn")),
                "userId": result.get("userId"),
                "username": result.get("username"),
                "avatar": result.get("avatar"),
                "message": result.get("message", ""),
                "browserOpen": True,
            }

        creds = credentials.load(platform)
        if creds is None:
            raise HTTPException(status_code=400, detail="no credentials configured")
        try:
            with adapter.open(creds.cookie, creds.user_agent) as session:
                result = session.check_auth()
        except PlatformError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - network errors reach the UI
            raise HTTPException(status_code=502, detail=f"{type(exc).__name__}: {exc}") from exc
        return {
            "loggedIn": result.logged_in,
            "userId": result.user_id,
            "username": result.username,
            "avatar": result.avatar,
            "message": result.message,
            "browserOpen": False,
        }

    @router.get("/platforms/{platform}/browser")
    def browser_status(platform: str) -> dict:
        adapter = adapter_for(platform)
        if getattr(adapter, "mode", "api") != "browser":
            raise HTTPException(status_code=400, detail="not a browser platform")
        return adapter.browser_status()

    @router.post("/platforms/{platform}/browser/close")
    def close_browser(platform: str) -> dict:
        adapter = adapter_for(platform)
        if getattr(adapter, "mode", "api") != "browser":
            raise HTTPException(status_code=400, detail="not a browser platform")
        return adapter.browser_close()

    @router.get("/folders", response_model=list[UploadFolder])
    def folders() -> list[dict]:
        return selection.list_folders(get_workspace().root)

    @router.get("/images", response_model=UploadImageList)
    def images(
        folder: str = Query(..., min_length=1),
        exclude_censored: bool = Query(True, alias="excludeCensored"),
    ) -> dict:
        try:
            return selection.list_images(get_workspace().root, folder, exclude_censored)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/image")
    def image(
        path: str = Query(..., min_length=1),
        size: int = Query(320, ge=64, le=1024),
    ) -> Response:
        try:
            data = selection.thumbnail(get_workspace().root, path, size)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=data,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @router.post("/jobs")
    def start(request: UploadStartRequest) -> dict:
        adapter = adapter_for(request.platform)
        if not request.names:
            raise HTTPException(status_code=400, detail="no images selected")
        browser_mode = getattr(adapter, "mode", "api") == "browser"
        creds = None if browser_mode else credentials.load(request.platform)
        if not browser_mode and creds is None:
            raise HTTPException(status_code=400, detail="no credentials configured")
        root = get_workspace().root
        try:
            selected = selection.resolve_selection(
                root, request.folder, request.names, request.excludeCensored
            )
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not selected:
            raise HTTPException(status_code=400, detail="no images selected")
        max_images = getattr(adapter, "max_images", None)
        if max_images and len(selected) > max_images:
            unit = getattr(adapter, "max_images_unit", "upload")
            detail = f"{adapter.name} supports at most {max_images} images per {unit}."
            if unit == "note":
                detail += " Select fewer (final/merged has 18)."
            raise HTTPException(status_code=400, detail=detail)

        title = (request.title or "").strip() or Path(root).name
        if browser_mode:
            job = jobs.submit(
                "upload",
                lambda current: service.run_browser_upload(
                    adapter,
                    root,
                    request.folder,
                    request.names,
                    exclude_censored=request.excludeCensored,
                    title=title,
                    category=request.category or "",
                    job=current,
                ),
            )
            return job.snapshot()

        cookie = creds.cookie if creds else ""
        user_agent = creds.user_agent if creds else ""
        job = jobs.submit(
            "upload",
            lambda current: service.run_upload(
                adapter,
                cookie,
                user_agent,
                root,
                request.folder,
                request.names,
                exclude_censored=request.excludeCensored,
                delay_ms=request.delayMs,
                create_draft=request.createDraft,
                title=title,
                cover=request.cover,
                job=current,
            ),
        )
        return job.snapshot()

    return router
