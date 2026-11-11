"""Koharu Layout RF-DETR Seg 2XL: manga text-area detection with bubble masks."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
from PIL import Image

from .base import LayoutMasks, LayoutRegion, LayoutResult, VisionUnavailable
from .config import detect_max_side, device, model_dir
from .reading_order import dedupe_regions

REPO_ID = "mayocream/koharu-layout-rfdetr-seg-2xl-1152"
MODEL_ID = "koharu-layout-rfdetr-seg-2xl-1152"
WEIGHT_FILE = "model.safetensors"
CLASS_NAMES = ["text", "onomatopoeia", "bubble", "panel"]
TEXT, ONOMATOPOEIA, BUBBLE, PANEL = 0, 1, 2, 3
# Per-class confidence thresholds recommended by the model card.
THRESHOLDS = {TEXT: 0.25, ONOMATOPOEIA: 0.20, BUBBLE: 0.50, PANEL: 0.50}
RESOLUTION = 1152
MIN_BOX_SIDE = 6
BUBBLE_COVERAGE = 0.6

_loaded: "KoharuLayoutDetector | None" = None
_load_lock = threading.Lock()


def weights_path() -> Path:
    return model_dir() / REPO_ID / WEIGHT_FILE


def installed() -> bool:
    return weights_path().is_file()


def download_weights() -> Path:
    if installed():
        return weights_path()
    try:
        from huggingface_hub import hf_hub_download
    except Exception as exc:  # noqa: BLE001 - optional dependency
        raise VisionUnavailable("huggingface_hub is not installed") from exc
    target = model_dir() / REPO_ID
    try:
        path = hf_hub_download(repo_id=REPO_ID, filename=WEIGHT_FILE, local_dir=str(target))
    except Exception as exc:  # noqa: BLE001 - network/auth failures are runtime errors
        raise VisionUnavailable(f"could not download {REPO_ID}: {exc}") from exc
    return Path(path)


class KoharuLayoutDetector:
    """Text/onomatopoeia boxes with bubble containment, in source pixels."""

    id = MODEL_ID

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()

    def detect(self, image: Image.Image) -> LayoutResult:
        model = self._ensure_model()
        # Detection runs at a bounded long edge; instance masks for a full-resolution
        # page would need gigabytes of booleans.
        scale, work = _scaled(image, detect_max_side())
        detections = model.predict(
            work,
            threshold=min(THRESHOLDS.values()),
            shape=(RESOLUTION, RESOLUTION),
            include_source_image=False,
        )
        xyxy, masks, class_ids, scores = _unpack(detections)
        if xyxy.shape[0] == 0:
            return LayoutResult(regions=[])

        keep = [
            index
            for index in range(xyxy.shape[0])
            if int(class_ids[index]) in THRESHOLDS
            and float(scores[index]) >= THRESHOLDS[int(class_ids[index])]
        ]
        bubble_indices = [index for index in keep if int(class_ids[index]) == BUBBLE]
        bubble_boxes = [xyxy[index].tolist() for index in bubble_indices]
        bubble_masks = (
            [_fit_mask(np.asarray(masks[index], dtype=bool), *work.size) for index in bubble_indices]
            if masks is not None
            else None
        )
        union_masks = _union_masks(work.size, masks, class_ids, keep)

        regions: list[LayoutRegion] = []
        for index in keep:
            class_id = int(class_ids[index])
            left, top, right, bottom = (float(value) for value in xyxy[index][:4])
            if class_id == PANEL:
                regions.append(
                    LayoutRegion(
                        x=max(0, round(left / scale)),
                        y=max(0, round(top / scale)),
                        w=max(1, round((right - left) / scale)),
                        h=max(1, round((bottom - top) / scale)),
                        source="panel",
                        score=float(scores[index]),
                    )
                )
                continue
            if class_id not in (TEXT, ONOMATOPOEIA):
                continue
            if right - left < MIN_BOX_SIDE or bottom - top < MIN_BOX_SIDE:
                continue
            owner = _bubble_owner(
                (left, top, right, bottom), bubble_boxes, bubble_masks
            )
            regions.append(
                LayoutRegion(
                    x=max(0, round(left / scale)),
                    y=max(0, round(top / scale)),
                    w=max(1, round((right - left) / scale)),
                    h=max(1, round((bottom - top) / scale)),
                    kind="inside_bubble" if owner is not None else "outside_bubble",
                    source="onomatopoeia" if class_id == ONOMATOPOEIA else "text",
                    score=float(scores[index]),
                    text_mask=(
                        _fit_mask(np.asarray(masks[index], dtype=bool), *work.size)
                        if masks is not None else None
                    ),
                    bubble_mask=bubble_masks[owner] if bubble_masks is not None and owner is not None else None,
                )
            )
        return LayoutResult(regions=dedupe_regions(regions), masks=union_masks)

    def _ensure_model(self):
        with self._lock:
            if self._model is None:
                self._model = _build_model()
            return self._model


def get_detector() -> KoharuLayoutDetector:
    global _loaded
    with _load_lock:
        if _loaded is None:
            _loaded = KoharuLayoutDetector()
        return _loaded


def _build_model():
    try:
        import torch
        from rfdetr import RFDETRSeg2XLarge
        from rfdetr.config import PretrainWeightsCompatibilityWarning
        from safetensors.torch import load_file
    except Exception as exc:  # noqa: BLE001 - optional dependencies
        raise VisionUnavailable(
            "rfdetr, torch and safetensors must be installed for the local layout detector"
        ) from exc

    weights = download_weights()

    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", PretrainWeightsCompatibilityWarning)
        model = RFDETRSeg2XLarge(
            pretrain_weights=None,
            resolution=RESOLUTION,
            num_select=160,
            num_classes=len(CLASS_NAMES),
        )
    incompatible = model.model.model.load_state_dict(load_file(str(weights), device="cpu"), strict=True)
    if incompatible.missing_keys or incompatible.unexpected_keys:
        raise VisionUnavailable(f"incompatible Koharu weights: {incompatible}")
    model.model.class_names = CLASS_NAMES.copy()
    if device() == "cuda":
        try:
            model.model.model.to(torch.device("cuda"))
            model.device = torch.device("cuda")
        except Exception:  # noqa: BLE001 - fall back to CPU on driver/shape issues
            model.model.model.to(torch.device("cpu"))
            model.device = torch.device("cpu")
    else:
        model.device = torch.device("cpu")
    return model


def _scaled(image: Image.Image, max_side: int) -> tuple[float, Image.Image]:
    work = image.convert("RGB")
    long_edge = max(work.size)
    if long_edge <= max_side:
        return 1.0, work
    scale = max_side / long_edge
    size = (max(1, round(work.width * scale)), max(1, round(work.height * scale)))
    return scale, work.resize(size, Image.Resampling.LANCZOS)


def _unpack(detections):
    """Normalise RF-DETR predictions to (xyxy, masks, class_ids, scores)."""
    xyxy = getattr(detections, "xyxy", None)
    if xyxy is not None:
        boxes = np.asarray(xyxy, dtype=float).reshape(-1, 4)
        masks = getattr(detections, "mask", None)
        class_ids = np.asarray(getattr(detections, "class_id", []), dtype=int).reshape(-1)
        scores = np.asarray(getattr(detections, "confidence", []), dtype=float).reshape(-1)
        return boxes, masks, class_ids, scores
    if isinstance(detections, (tuple, list)) and detections:
        boxes = np.asarray(detections[0], dtype=float).reshape(-1, 4)
        masks = detections[1] if len(detections) > 1 else None
        class_ids = np.asarray(detections[2], dtype=int).reshape(-1)
        scores = np.asarray(detections[3], dtype=float).reshape(-1)
        return boxes, masks, class_ids, scores
    raise VisionUnavailable("unexpected layout detector output")


def _union_masks(work_size, masks, class_ids, keep) -> LayoutMasks | None:
    """Merge every kept detection into one boolean mask per class."""
    if masks is None:
        return None
    width, height = work_size
    buckets: dict[str, np.ndarray] = {}
    for index in keep:
        kind = _mask_kind(int(class_ids[index]))
        if kind is None:
            continue
        array = buckets.setdefault(kind, np.zeros((height, width), dtype=bool))
        array |= _fit_mask(np.asarray(masks[index], dtype=bool), width, height)
    if not buckets:
        return None
    return LayoutMasks(
        width=width,
        height=height,
        text=buckets.get("text"),
        bubble=buckets.get("bubble"),
        panel=buckets.get("panel"),
    )


def _mask_kind(class_id: int) -> str | None:
    if class_id in (TEXT, ONOMATOPOEIA):
        return "text"
    if class_id == BUBBLE:
        return "bubble"
    if class_id == PANEL:
        return "panel"
    return None


def _fit_mask(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    if mask.shape == (height, width):
        return mask
    resized = Image.fromarray(mask.astype(np.uint8) * 255).resize(
        (width, height), Image.Resampling.NEAREST
    )
    return np.asarray(resized, dtype=bool)


def _bubble_owner(
    box: tuple[float, float, float, float],
    bubble_boxes: list[list[float]],
    bubble_masks: list[np.ndarray] | None,
) -> int | None:
    left, top, right, bottom = box
    candidates: list[tuple[float, float, int]] = []
    for index, bubble in enumerate(bubble_boxes):
        if right <= bubble[0] or left >= bubble[2] or bottom <= bubble[1] or top >= bubble[3]:
            continue
        if bubble_masks is None:
            center_x = (left + right) / 2
            center_y = (top + bottom) / 2
            if bubble[0] <= center_x <= bubble[2] and bubble[1] <= center_y <= bubble[3]:
                area = (bubble[2] - bubble[0]) * (bubble[3] - bubble[1])
                candidates.append((1.0, -area, index))
            continue
        mask = bubble_masks[index]
        height, width = mask.shape[:2]
        x0 = max(0, min(width - 1, int(left)))
        x1 = max(x0 + 1, min(width, int(right)))
        y0 = max(0, min(height - 1, int(top)))
        y1 = max(y0 + 1, min(height, int(bottom)))
        coverage = float(mask[y0:y1, x0:x1].mean())
        if coverage >= BUBBLE_COVERAGE:
            candidates.append((coverage, -float(mask.sum()), index))
    return max(candidates)[2] if candidates else None
