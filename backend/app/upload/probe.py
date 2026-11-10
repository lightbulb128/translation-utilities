"""Probe Bilibili credentials and a single image upload.

Run from ``backend/``:
    ..\\.venv\\Scripts\\python.exe -m app.upload.probe --folder final/compressed --limit 1
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..jobs import Job
from . import credentials, registry, selection
from .base import PlatformError
from .bilibili import BilibiliAdapter


def _workspace_root() -> Path:
    state = Path(__file__).resolve().parents[3] / ".state" / "workspace.json"
    try:
        raw = json.loads(state.read_text(encoding="utf-8-sig"))
        root = Path(raw["root"])
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        raise SystemExit("no workspace is remembered; open one in the app first")
    if not root.is_dir():
        raise SystemExit(f"remembered workspace is gone: {root}")
    return root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", default="final/compressed")
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--endpoint", choices=("bfs", "cover"), default="bfs")
    parser.add_argument("--draft-title", default="")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)

    root = _workspace_root()
    creds = credentials.load("bilibili")
    if creds is None:
        raise SystemExit("no Bilibili credentials; save them in the Upload page first")

    listing = selection.list_images(root, args.folder, exclude_censored=True)
    names = [image["name"] for image in listing["images"] if not image["excluded"]]
    if not names:
        raise SystemExit(f"no uploadable images in {args.folder}")
    if not args.all:
        names = names[: max(1, args.limit)]

    adapter = BilibiliAdapter(endpoint=args.endpoint)
    job = Job("upload-probe")
    uploaded = []
    try:
        with adapter.open(creds.cookie, creds.user_agent) as session:
            auth = session.check_auth()
            print(
                json.dumps(
                    {
                        "loggedIn": auth.logged_in,
                        "username": auth.username,
                        "userId": auth.user_id,
                        "message": auth.message,
                    },
                    ensure_ascii=False,
                )
            )
            if not auth.logged_in:
                return 1
            for name in names:
                print(f"uploading {name} ...", flush=True)
                result = session.upload_image(selection.resolve_file(root, args.folder, name), job=job)
                print(f"  -> {result.url}", flush=True)
                uploaded.append(result)
            if args.draft_title and uploaded:
                html = "\n".join(f'<p><img src="{item.url}" /></p>' for item in uploaded)
                draft = session.create_draft(title=args.draft_title, html=html)
                print(f"draft {draft.aid}: {draft.edit_url}")
    except PlatformError as exc:
        print(f"error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
