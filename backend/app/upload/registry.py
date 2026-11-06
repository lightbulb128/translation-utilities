"""Platform adapter registry."""

from __future__ import annotations

from .base import PlatformAdapter
from .bilibili import BilibiliAdapter
from .ehentai import EhentaiAdapter
from .xiaohongshu import XiaohongshuAdapter

_ADAPTERS: dict[str, PlatformAdapter] = {
    "bilibili": BilibiliAdapter(),
    "xiaohongshu": XiaohongshuAdapter(),
    "ehentai": EhentaiAdapter(),
}

def get(platform: str) -> PlatformAdapter:
    adapter = _ADAPTERS.get(platform)
    if adapter is None:
        raise KeyError(platform)
    return adapter


def list_platforms() -> list[dict]:
    return [
        {
            "id": adapter.id,
            "name": adapter.name,
            "description": adapter.description,
            "ready": adapter.ready,
            "hint": adapter.hint,
            "mode": getattr(adapter, "mode", "api"),
            "authMode": getattr(adapter, "auth_mode", "cookie"),
            "maxImages": getattr(adapter, "max_images", None),
            "maxImagesUnit": getattr(adapter, "max_images_unit", "upload"),
            "preferredFolder": getattr(adapter, "preferred_folder", None),
            "handoffHint": getattr(adapter, "handoff_hint", ""),
        }
        for adapter in _ADAPTERS.values()
    ]
