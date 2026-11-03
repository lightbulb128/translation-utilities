"""Detection behaviour on synthetic pages with a known tilt."""

from __future__ import annotations

import cv2
import numpy as np

from app.detect import detect_page


def make_scan(angle: float, width: int = 700, height: int = 1000) -> np.ndarray:
    canvas = np.full((1400, 1000), 10, np.uint8)
    canvas[180 : 180 + height, 150 : 150 + width] = 232
    cv2.rectangle(canvas, (150, 180), (150 + width - 1, 180 + height - 1), 170, 2)
    cv2.putText(canvas, "TEXT", (300, 700), cv2.FONT_HERSHEY_SIMPLEX, 3, 40, 8)
    matrix = cv2.getRotationMatrix2D((500, 700), angle, 1.0)
    return cv2.warpAffine(canvas, matrix, (1000, 1400), borderValue=10)


def test_recovers_rotation_and_page_box() -> None:
    for angle in (1.0, 0.4, -0.75, -2.5):
        image = make_scan(angle)
        small = cv2.resize(image, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA)
        detection = detect_page(small)
        assert abs(detection.angle + angle) < 0.06, f"{angle}: got {detection.angle}"
        assert detection.confidence >= 0.6
        crop = detection.crop
        # Page is 420x600 at 0.6 scale, plus the bounding box of the rotation.
        assert 410 <= crop["w"] <= 452
        assert 590 <= crop["h"] <= 640


def test_reports_when_sheet_touches_the_scan_edge() -> None:
    image = make_scan(0.0)
    shifted = np.roll(image, -150, axis=1)
    small = cv2.resize(shifted, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA)
    detection = detect_page(small)
    assert any("touches" in warning for warning in detection.warnings)


def test_blank_scan_does_not_crash() -> None:
    detection = detect_page(np.full((400, 300), 255, np.uint8))
    assert detection.crop["w"] > 0 and detection.crop["h"] > 0
    assert detection.warnings
