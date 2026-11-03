"""Print the ``text`` block for ``embed.json`` from a font file.

Photoshop matches text layers by the font's **PostScript name** (name table ID 6),
not by the family name shown in the font menus, and the CoolType font record also
needs the outline type (TrueType/CFF) and script class. All three are read from
the font file, so pointing ``text.font`` at any ``.ttf``/``.otf``/``.ttc`` is
enough; this command shows what was resolved so it can be pasted (or overridden)
explicitly.

    cd backend
    ..\\.venv\\Scripts\\python.exe -m app.font_info "C:/Windows/Fonts/msyh.ttc"
    ..\\.venv\\Scripts\\python.exe -m app.font_info        # the configured font
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .embed_config import FONT_CANDIDATES, font_metadata, load_config

# Directories whose contents Photoshop/Windows makes available to applications.
FONT_DIRS = (
    Path("C:/Windows/Fonts"),
    Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
    Path("/Library/Fonts"),
    Path("/System/Library/Fonts"),
    Path.home() / "Library/Fonts",
    Path("/usr/share/fonts"),
    Path.home() / ".local/share/fonts",
)


def is_in_font_dir(path: Path) -> bool:
    resolved = path.resolve()
    for folder in FONT_DIRS:
        try:
            resolved.relative_to(folder.resolve())
        except (ValueError, OSError):
            continue
        return True
    return False


def describe(path: Path | None) -> dict[str, object]:
    meta = font_metadata(path)
    return {
        "font": str(path) if path else None,
        "postscript": meta["postscript"],
        "family": meta["family"],
        "font_type": meta["font_type"],
        "font_script": meta["font_script"],
        "installed": bool(path and path.is_file() and is_in_font_dir(path)),
    }


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")  # CJK family names, odd consoles
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(
        prog="python -m app.font_info",
        description="Show the embed.json text settings for a font file.",
    )
    parser.add_argument("font", nargs="?", help="font file; defaults to the configured one")
    parser.add_argument("--json", action="store_true", help="print only the embed.json block")
    args = parser.parse_args(argv)

    config = load_config()
    path = Path(args.font).expanduser() if args.font else config.text.font
    if path is None or not path.is_file():
        print("font not found: " + (str(path) if path else "(none configured)"))
        print("pass a path, or set text.font in embed.json. Candidates:")
        for candidate in FONT_CANDIDATES:
            marker = "*" if Path(candidate).is_file() else " "
            print(f" {marker} {candidate}")
        return 1

    info = describe(path)
    postscript = str(info["postscript"] or config.text.psd_font_name)
    block = {
        "text": {
            "font": str(path).replace("\\", "/"),
            "psdFontName": postscript,
            "psdFontType": int(info["font_type"] or 0),
            "psdFontScript": int(info["font_script"] or 0),
            "includeTextEngine": config.text.include_text_engine,
            "defaultFontSize": config.text.default_font_size,
        }
    }

    if args.json:
        print(json.dumps(block, ensure_ascii=False, indent=2))
        return 0

    print(f"file        {path}")
    print(f"postscript  {postscript}")
    print(f"family      {info['family'] or '-'}")
    print(f"font type   {info['font_type']}  (1 = TrueType outlines, 0 = CFF, 2 = CID-keyed CFF)")
    print(f"font script {info['font_script']}  (3 = CJK, 0 = other)")
    if not info["installed"]:
        print()
        print("note: the file is outside the system font folders. Photoshop needs the")
        print("      font installed; install this file (or any file with the same")
        print("      PostScript name) or the text falls back to a substitute face.")
    print()
    print("embed.json:")
    print(json.dumps(block, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
