"""Platform adapter registry."""

from __future__ import annotations

from .base import PlatformAdapter
from .bilibili import BilibiliAdapter
from .xiaohongshu import XiaohongshuAdapter

_ADAPTERS: dict[str, PlatformAdapter] = {
    "bilibili": BilibiliAdapter(),
    "xiaohongshu": XiaohongshuAdapter(),
}

_PLACEHOLDERS = [
    {
        "id": "ehentai",
        "name": "E-Hentai",
        "description": "Coming soon.",
        "ready": False,
        "hint": "",
        "mode": "api",
        "authMode": "cookie",
        "maxImages": None,
    },
    {
        "id": "weibo",
        "name": "Weibo",
        "description": "Coming soon.",
        "ready": False,
        "hint": "",
        "mode": "api",
        "authMode": "cookie",
        "maxImages": None,
    },
]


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
        }
        for adapter in _ADAPTERS.values()
    ] + _PLACEHOLDERS
