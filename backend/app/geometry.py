"""Rotation/crop math shared by detection, preview and export.

Convention: a positive ``angle`` rotates the page content counter-clockwise
(as seen on screen), matching ``cv2.getRotationMatrix2D``. The rotated frame is
the axis-aligned bounding box of the rotated source image, and crop rectangles
are expressed in that frame.
"""

from __future__ import annotations

import math

import cv2
import numpy as np


def rotated_size(angle: float, w: int, h: int) -> tuple[int, int]:
    a = math.radians(angle)
    cos, sin = abs(math.cos(a)), abs(math.sin(a))
    return int(round(h * sin + w * cos)), int(round(h * cos + w * sin))


def rotation_matrix(angle: float, w: int, h: int) -> tuple[np.ndarray, int, int]:
    nw, nh = rotated_size(angle, w, h)
    cx, cy = w / 2.0, h / 2.0
    m = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
    m[0, 2] += nw / 2.0 - cx
    m[1, 2] += nh / 2.0 - cy
    return m, nw, nh


def clamp_crop(x: float, y: float, w: float, h: float, nw: int, nh: int) -> dict[str, int]:
    w = int(min(max(1, round(w)), nw))
    h = int(min(max(1, round(h)), nh))
    x = int(round(min(max(x, 0), nw - w)))
    y = int(round(min(max(y, 0), nh - h)))
    return {"x": x, "y": y, "w": w, "h": h}


def center_crop(w: int, h: int, nw: int, nh: int, cx: float, cy: float) -> dict[str, int]:
    """Crop of size (w, h) centred on (cx, cy), clamped into the rotated frame."""
    return clamp_crop(cx - w / 2.0, cy - h / 2.0, w, h, nw, nh)


def format_angle(angle: float) -> float:
    value = round(float(angle), 3)
    if value <= -45.0:
        value += 90.0
    elif value > 45.0:
        value -= 90.0
    return round(value, 3)
