"""Platform adapter registry."""

from __future__ import annotations

from .base import PlatformAdapter
from .bilibili import BilibiliAdapter

_ADAPTERS: dict[str, PlatformAdapter] = {
    "bilibili": BilibiliAdapter(),
}

_PLACEHOLDERS = [
    {
        "id": "xiaohongshu",
        "name": "Xiaohongshu",
        "description": "Coming soon.",
        "ready": False,
        "hint": "",
    },
    {
        "id": "ehentai",
        "name": "E-Hentai",
        "description": "Coming soon.",
        "ready": False,
        "hint": "",
    },
    {
        "id": "weibo",
        "name": "Weibo",
        "description": "Coming soon.",
        "ready": False,
        "hint": "",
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
        }
        for adapter in _ADAPTERS.values()
    ] + _PLACEHOLDERS
