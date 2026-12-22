#!/usr/bin/env python3
"""Reorder sequentially numbered scan files.

Source files are named ``r<number>.<ext>``, for example ``r0001.png`` or
``r12.jpg``. Sorted by number, the first file keeps the first position, the
second file moves to the last position, and every following file shifts up by
one::

    r0001 -> 01
    r0002 -> x        x = number of pictures
    r0003 -> 02
    r0004 -> 03

Output names are zero padded for the folder size: 2 digits below 100 pictures,
3 digits below 1000, and so on. Each file keeps its own extension. Nothing is
renamed unless ``--apply`` is given; without it the script only prints the
planned renames.

Usage::

    python rename_scan.py <folder>            # dry run
    python rename_scan.py <folder> --apply    # rename
"""

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

IMAGE_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
)
NAME_PATTERN = re.compile(r"^r(\d+)$", re.IGNORECASE)
MIN_DIGITS = 2


@dataclass(frozen=True)
class Rename:
    source: Path
    target: Path


def number_of(path: Path) -> int:
    match = NAME_PATTERN.match(path.stem)
    if match is None:  # callers only pass matching files
        raise ValueError(f"not a scan file name: {path.name}")
    return int(match.group(1))


def scan_files(folder: Path) -> list[Path]:
    files = [
        entry
        for entry in folder.iterdir()
        if entry.is_file()
        and entry.suffix.lower() in IMAGE_SUFFIXES
        and NAME_PATTERN.match(entry.stem)
    ]
    files.sort(key=lambda path: (number_of(path), path.name.casefold()))
    return files


def ignored_images(folder: Path) -> list[Path]:
    ignored = [
        entry
        for entry in folder.iterdir()
        if entry.is_file()
        and entry.suffix.lower() in IMAGE_SUFFIXES
        and NAME_PATTERN.match(entry.stem) is None
    ]
    ignored.sort(key=lambda path: path.name.casefold())
    return ignored


def build_plan(files: list[Path]) -> list[Rename]:
    count = len(files)
    width = max(MIN_DIGITS, len(str(count)))
    plan = []
    for position, source in enumerate(files, start=1):
        if position == 1:
            number = 1
        elif position == 2:
            number = count
        else:
            number = position - 1
        plan.append(
            Rename(source, source.with_name(f"{number:0{width}d}{source.suffix}"))
        )
    return plan


def find_problems(plan: list[Rename], files: list[Path]) -> list[str]:
    problems: list[str] = []

    counts: dict[int, int] = {}
    for path in files:
        number = number_of(path)
        counts[number] = counts.get(number, 0) + 1
    for number, count in sorted(counts.items()):
        if count > 1:
            names = ", ".join(path.name for path in files if number_of(path) == number)
            problems.append(f"duplicate source number r{number}: {names}")

    targets: dict[str, str] = {}
    for item in plan:
        key = item.target.name.casefold()
        if key in targets:
            problems.append(
                f"two files would be renamed to {item.target.name}: "
                f"{targets[key]}, {item.source.name}"
            )
        else:
            targets[key] = item.source.name
        if item.target.exists():
            problems.append(
                f"target already exists: {item.target.name} "
                f"(from {item.source.name})"
            )
    return problems


def apply_plan(plan: list[Rename]) -> bool:
    done: list[Rename] = []
    for item in plan:
        try:
            item.source.rename(item.target)
        except OSError as error:
            print(f"error: cannot rename {item.source.name}: {error}", file=sys.stderr)
            for moved in reversed(done):
                try:
                    moved.target.rename(moved.source)
                except OSError as restore_error:
                    print(
                        f"warning: could not restore {moved.target.name}: "
                        f"{restore_error}",
                        file=sys.stderr,
                    )
            return False
        done.append(item)
        print(f"{item.source.name} -> {item.target.name}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rename_scan.py",
        description=(
            "Reorder sequentially numbered scan files (r0001.png, r0002.png, ...). "
            "The first file becomes 01, the second file becomes the last number "
            "and each later file shifts up by one."
        ),
    )
    parser.add_argument("folder", type=Path, help="folder containing the scan images")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="actually rename the files (default: print the plan only)",
    )
    args = parser.parse_args(argv)

    folder: Path = args.folder
    if not folder.is_dir():
        print(f"error: not a folder: {folder}", file=sys.stderr)
        return 2

    files = scan_files(folder)
    if not files:
        print(f"error: no r<number> image files in {folder}", file=sys.stderr)
        return 1

    plan = build_plan(files)
    problems = find_problems(plan, files)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        print("Nothing was renamed.", file=sys.stderr)
        return 2

    ignored = ignored_images(folder)
    if ignored:
        names = ", ".join(path.name for path in ignored[:5])
        more = "" if len(ignored) <= 5 else f", +{len(ignored) - 5} more"
        print(f"note: ignoring image(s) not named r<number>.<ext>: {names}{more}")

    if args.apply:
        if not apply_plan(plan):
            return 1
        print(f"Renamed {len(plan)} file(s).")
    else:
        for item in plan:
            print(f"{item.source.name} -> {item.target.name}")
        print(
            f"Dry run: {len(plan)} file(s) would be renamed. "
            "Re-run with --apply to rename them."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
