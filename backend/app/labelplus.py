"""LabelPlus translation export.

The .txt layout mirrors a LabelPlus project file: a fixed header, then one
``>>>>>>>>[page]<<<<<<<<`` heading per page followed by one label block per text
region. Each label block records the per-page index, the region's top-center
point as fractions of the page, the group index (1 = inside bubble, 2 = outside
bubble) and the translated text. Regions without a translation are skipped, and
a page with no translated region gets no heading at all.

The export lands in ``translate/labelplus.txt`` and an identical copy is written
to ``raw/labelplus.txt`` next to the source images (non-image files are ignored
by page discovery).
"""

from __future__ import annotations

from pathlib import Path

from .translate_store import TranslateStore

FILENAME = "labelplus.txt"

INSIDE_BUBBLE = 1
OUTSIDE_BUBBLE = 2
KIND_GROUPS = {"inside_bubble": INSIDE_BUBBLE, "outside_bubble": OUTSIDE_BUBBLE}

HEADER = "1,0\n-\n框内\n框外\n-\nDefault Comment\nYou can edit me\n\n"


def render(store: TranslateStore) -> tuple[str, dict[str, int]]:
    """Return the file content plus page/label statistics."""
    blocks: list[str] = []
    pages = 0
    labels = 0
    untranslated = 0
    for page in store.pages:
        document = store.load_document(page.id)
        items: list[str] = []
        for bubble in sorted(document.bubbles, key=lambda bubble: bubble.order):
            translation = label_text(bubble.translation)
            if not translation.strip():
                untranslated += 1
                continue
            labels += 1
            x = relative(bubble.box.x + bubble.box.w / 2, page.width)
            y = relative(bubble.box.y, page.height)
            group = KIND_GROUPS[bubble.kind]
            items.append(
                f"----------------[{len(items) + 1}]----------------[{x:.3f},{y:.3f},{group}]\n"
                f"{translation}\n\n"
            )
        if not items:
            continue
        pages += 1
        blocks.append(f">>>>>>>>[{page.name}]<<<<<<<<\n" + "".join(items))
    return "\n".join([HEADER, *blocks]), {
        "pages": pages,
        "labels": labels,
        "untranslated": untranslated,
    }


def export(store: TranslateStore, *, overwrite: bool = False) -> dict:
    target = store.export_path(FILENAME)
    copy = input_path(store)
    if not overwrite:
        for path in (target, copy):
            if path.exists():
                raise FileExistsError(f"{path.name} already exists in {path.parent}")
    content, stats = render(store)
    payload = content.replace("\n", "\r\n")
    for path in (target, copy):
        store.write_export(
            path,
            payload,
            encoding="utf-8-sig",
            newline="",
        )
    return {"path": str(target), "copy": str(copy), **stats}


def input_path(store: TranslateStore) -> Path:
    """The copy written into the Step 4 source folder, beside the page images."""
    return store.input_dir / FILENAME


def relative(value: float, extent: int) -> float:
    if extent <= 0:
        return 0.0
    return min(1.0, max(0.0, value / extent))


def label_text(text: str) -> str:
    """Normalize line endings and drop trailing blank lines so label gaps stay exact."""
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")