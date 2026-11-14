"""LabelPlus export for Embed v3.

Exports the *unaccepted* visible text layers, so the exported PNG (which bakes
only accepted lettering) plus this file can seed a later PSD pass. Each label
records the layer's top-centre anchor as a fraction of the page, so LabelPlus
places text exactly where the block sits. Pages without such a layer are
omitted entirely.
"""

from __future__ import annotations

from .. import labelplus
from .store import Embed3Store, _atomic_write

FILENAME = "labelplus.txt"


def render(store: Embed3Store) -> tuple[str, dict[str, int]]:
    """Return the file content plus page/label statistics."""
    blocks: list[str] = []
    pages = 0
    labels = 0
    accepted = 0
    for page in store.pages:
        document = store.load_document(page.id)
        accepted += sum(1 for layer in document.texts if layer.accepted)
        pending = [
            layer for layer in document.texts
            if layer.visible and not layer.accepted and layer.text.strip()
        ]
        if not pending:
            continue
        pages += 1
        # Reading order: rows top to bottom, then right to left.
        pending.sort(key=lambda layer: (round(layer.y), -layer.anchorX))
        items: list[str] = []
        for index, layer in enumerate(pending, start=1):
            labels += 1
            x = labelplus.relative(layer.anchorX, page.width)
            y = labelplus.relative(layer.y, page.height)
            group = labelplus.INSIDE_BUBBLE if layer.bubbleId else labelplus.OUTSIDE_BUBBLE
            items.append(
                f"----------------[{index}]----------------[{x:.3f},{y:.3f},{group}]\n"
                f"{labelplus.label_text(layer.text)}\n\n"
            )
        blocks.append(f">>>>>>>>[{page.name}]<<<<<<<<\n" + "".join(items))
    return "\n".join([labelplus.HEADER, *blocks]), {
        "pages": pages,
        "labels": labels,
        "accepted": accepted,
    }


def export(store: Embed3Store, *, overwrite: bool = False) -> dict:
    target = store.output_dir / FILENAME
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target.name} already exists in {target.parent}")
    content, stats = render(store)
    _atomic_write(
        target,
        content.replace("\n", "\r\n"),
        encoding="utf-8-sig",
        newline="",
    )
    return {"path": str(target), **stats}
