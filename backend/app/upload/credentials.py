"""Per-platform credentials stored outside the workspace."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = ROOT / ".state" / "upload"


def parse_cookie(raw: str) -> dict[str, str]:
    """Parse a Cookie header (or ``document.cookie``) into name/value pairs."""
    text = raw.strip()
    if not text:
        return {}
    cookies: dict[str, str] = {}
    for line in text.replace("\n", ";").split(";"):
        part = line.strip()
        if not part:
            continue
        if part.lower().startswith("cookie:"):
            part = part[7:].strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        if not name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        cookies[name] = value
    return cookies


@dataclass(frozen=True)
class PlatformCredentials:
    cookie: str
    user_agent: str = ""
    updated: float | None = None

    @property
    def cookies(self) -> dict[str, str]:
        return parse_cookie(self.cookie)


def _path(platform: str) -> Path:
    safe = "".join(ch for ch in platform if ch.isalnum() or ch in "-_")
    if not safe:
        raise ValueError(f"invalid platform id: {platform!r}")
    return STATE_DIR / f"{safe}.json"


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else None


def load(platform: str) -> PlatformCredentials | None:
    try:
        raw = json.loads(_path(platform).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        raw = None
    if isinstance(raw, dict) and isinstance(raw.get("cookie"), str) and raw["cookie"].strip():
        updated = raw.get("updated")
        return PlatformCredentials(
            cookie=raw["cookie"].strip(),
            user_agent=str(raw.get("userAgent") or ""),
            updated=float(updated) if isinstance(updated, (int, float)) else None,
        )
    env = _env(f"UPLOAD_{platform.upper()}_COOKIE") or _env(f"{platform.upper()}_COOKIE")
    if env:
        return PlatformCredentials(cookie=env)
    return None


def save(platform: str, cookie: str, user_agent: str = "") -> PlatformCredentials:
    normalized = cookie.strip()
    path = _path(platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    updated = time.time()
    data = {"cookie": normalized, "userAgent": user_agent.strip(), "updated": updated}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return PlatformCredentials(cookie=normalized, user_agent=user_agent.strip(), updated=updated)


def clear(platform: str) -> None:
    try:
        _path(platform).unlink(missing_ok=True)
    except ValueError:
        return


def describe(platform: str, required: tuple[str, ...] = ()) -> dict:
    creds = load(platform)
    if creds is None:
        return {
            "configured": False,
            "cookieNames": [],
            "missing": list(required),
            "updated": None,
        }
    cookies = creds.cookies
    return {
        "configured": True,
        "cookieNames": sorted(cookies),
        "missing": [name for name in required if name not in cookies],
        "updated": creds.updated,
    }
