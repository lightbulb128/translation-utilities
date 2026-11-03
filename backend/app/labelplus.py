"""LabelPlus translation export.

The .txt layout mirrors a LabelPlus project file: a fixed header, then one
``>>>>>>>>[page]<<<<<<<<`` heading per page followed by one label block per text
region. Each label block records the per-page index, the region's top-center
point as fractions of the page, the group index (1 = inside bubble, 2 = outside
bubble) and the translated text.
"""

from __future__ import annotations

from .translate_store import TranslateStore

FILENAME = "labelplus.txt"

INSIDE_BUBBLE = 1
OUTSIDE_BUBBLE = 2
KIND_GROUPS = {"inside_bubble": INSIDE_BUBBLE, "outside_bubble": OUTSIDE_BUBBLE}

HEADER = "1,0\n-\n框内\n框外\n-\nDefault Comment\nYou can edit me\n\n"


def render(store: TranslateStore) -> tuple[str, dict[str, int]]:
    """Return the file content plus page/label statistics."""
    blocks: list[str] = []
    labels = 0
    untranslated = 0
    for page in store.pages:
        document = store.load_document(page.id)
        items: list[str] = []
        bubbles = sorted(document.bubbles, key=lambda bubble: bubble.order)
        for index, bubble in enumerate(bubbles, start=1):
            labels += 1
            translation = _label_text(bubble.translation)
            if not translation.strip():
                untranslated += 1
            x = _relative(bubble.box.x + bubble.box.w / 2, page.width)
            y = _relative(bubble.box.y, page.height)
            group = KIND_GROUPS[bubble.kind]
            items.append(
                f"----------------[{index}]----------------[{x:.3f},{y:.3f},{group}]\n"
                f"{translation}\n\n"
            )
        blocks.append(f">>>>>>>>[{page.name}]<<<<<<<<\n" + "".join(items))
    return "\n".join([HEADER, *blocks]), {
        "pages": len(store.pages),
        "labels": labels,
        "untranslated": untranslated,
    }


def export(store: TranslateStore, *, overwrite: bool = False) -> dict:
    target = store.export_path(FILENAME)
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target.name} already exists in {target.parent}")
    content, stats = render(store)
    store.write_export(
        target,
        content.replace("\n", "\r\n"),
        encoding="utf-8-sig",
        newline="",
    )
    return {"path": str(target), **stats}


def _relative(value: float, extent: int) -> float:
    if extent <= 0:
        return 0.0
    return min(1.0, max(0.0, value / extent))


def _label_text(text: str) -> str:
    """Normalize line endings and drop trailing blank lines so label gaps stay exact."""
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")