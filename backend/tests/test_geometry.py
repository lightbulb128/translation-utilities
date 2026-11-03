"""Geometry invariants shared by detection, preview and export."""

from __future__ import annotations

import cv2
import numpy as np

from app.geometry import clamp_crop, format_angle, rotated_size, rotation_matrix


def test_rotated_size_matches_cv2_frame() -> None:
    for angle in (0.0, 0.4, -0.77, 90.0, 37.5):
        width, height = 1200, 1600
        expected_w, expected_h = rotated_size(angle, width, height)
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
        cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
        assert expected_w == int(round(height * sin + width * cos))
        assert expected_h == int(round(height * cos + width * sin))


def test_page_is_flattened_by_opposite_rotation() -> None:
    """A sheet tilted by +a must come back level when the content rotates by +a."""
    width, height = 900, 1200
    canvas = np.full((1500, 1200), 8, np.uint8)
    canvas[120 : 120 + height, 120 : 120 + width] = 235
    cv2.rectangle(canvas, (120, 120), (120 + width - 1, 120 + height - 1), 180, 3)

    angle = 0.8
    tilt = cv2.getRotationMatrix2D((600, 750), angle, 1.0)
    tilted = cv2.warpAffine(canvas, tilt, (1200, 1500), borderValue=8)

    matrix, nw, nh = rotation_matrix(-angle, 1200, 1500)
    corrected = cv2.warpAffine(tilted, matrix, (nw, nh), borderValue=8)

    mask = corrected > 100
    columns = np.where(mask.any(axis=0))[0]
    inner = columns[columns > columns[0] + 60]
    inner = inner[inner < inner[-1] - 60]
    top = np.argmax(mask[:, inner], axis=0).astype(float)
    slope = float(np.polyfit(np.arange(inner.size), top, 1)[0])
    assert abs(slope) < 0.01, f"edge still tilted: slope={slope}"


def test_clamp_crop_keeps_rect_inside_frame() -> None:
    assert clamp_crop(-50, -20, 500, 400, 300, 200) == {"x": 0, "y": 0, "w": 300, "h": 200}
    assert clamp_crop(1000, 1000, 200, 100, 800, 600) == {"x": 600, "y": 500, "w": 200, "h": 100}
    assert clamp_crop(10, 10, 0, 0, 800, 600) == {"x": 10, "y": 10, "w": 1, "h": 1}


def test_format_angle_wraps_to_small_corrections() -> None:
    assert format_angle(-89.9) == 0.1
    assert format_angle(89.9) == -0.1
    assert format_angle(0.33333) == 0.333
    assert format_angle(-0.0) == 0.0
