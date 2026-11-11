"""Protocols shared by the local layout detector and OCR recognisers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from PIL import Image


class VisionUnavailable(RuntimeError):
    """Raised when a local model cannot run (missing package or weights)."""


@dataclass(frozen=True)
class LayoutRegion:
    """One text area found by the layout detector, in source pixels."""

    x: int
    y: int
    w: int
    h: int
    kind: str = "outside_bubble"
    source: str = "text"
    score: float = 0.0
    text_mask: np.ndarray | None = field(default=None, repr=False, compare=False)
    bubble_mask: np.ndarray | None = field(default=None, repr=False, compare=False)

    def as_box(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


@dataclass(frozen=True)
class LayoutMasks:
    """Union masks for one page at the detector's working resolution (not source px)."""

    width: int
    height: int
    text: np.ndarray | None = field(default=None, repr=False, compare=False)
    bubble: np.ndarray | None = field(default=None, repr=False, compare=False)
    panel: np.ndarray | None = field(default=None, repr=False, compare=False)

    def present(self) -> dict[str, np.ndarray]:
        names = ("text", "bubble", "panel")
        return {name: getattr(self, name) for name in names if getattr(self, name) is not None}


@dataclass(frozen=True)
class LayoutResult:
    regions: list[LayoutRegion]
    masks: LayoutMasks | None = None


class LayoutDetector(Protocol):
    id: str

    def detect(self, image: Image.Image) -> LayoutResult: ...


class TextRecognizer(Protocol):
    id: str

    def read(self, image: Image.Image) -> str: ...
