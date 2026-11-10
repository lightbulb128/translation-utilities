"""Protocols shared by the local layout detector and OCR recognisers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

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

    def as_box(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


class LayoutDetector(Protocol):
    id: str

    def detect(self, image: Image.Image) -> list[LayoutRegion]: ...


class TextRecognizer(Protocol):
    id: str

    def read(self, image: Image.Image) -> str: ...
