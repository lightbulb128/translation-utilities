"""Editable import plans; inference is explicit and never part of replay/export."""

from __future__ import annotations

import hashlib
import json

import cv2
import numpy as np

from ..inpaint import config as inpaint_config
from ..inpaint import registry as inpaint
from ..inpaint.download import AOT, FLUX2_FILES, FLUX3_FILES, FLUX3_PUP_FILES, LAMA, ROREM_FILES, SD_CLI_VERSION
from ..jobs import Job
from ..models import (
    Embed3CleanupState,
    Embed3FillOp,
    Embed3ImportChoice,
    Embed3ImportEntry,
    Embed3ImportPreviewResult,
    Embed3ImportResult,
    Embed3PageDoc,
    Embed3SelectionOp,
    Embed3SelectionSource,
    Embed3TextLayer,
    TranslatePageDoc,
)
from . import raster, smart
from . import generate
from .fonts import registry
from .store import Embed3Store, _atomic_write, _lock_for

REVIEW_VERSION = 1


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _model_stamp(model: str, upsample_prompt: bool = False) -> list:
    files = {
        "lama": (LAMA,), "aot": (AOT,), "rorem": ROREM_FILES,
        "flux2": FLUX2_FILES, "flux3": FLUX3_FILES,
    }[model]
    if model == "flux3" and upsample_prompt:
        files = (*files, *FLUX3_PUP_FILES)
    stamps = []
    for file in files:
        path = file.local_path()
        stat = path.stat() if path.is_file() else None
        stamps.append([file.repo, file.filename, [stat.st_mtime_ns, stat.st_size] if stat else None])
    runtime = inpaint_config.sd_cli_path() if model in ("rorem", "flux2", "flux3") else None
    if runtime:
        stat = runtime.stat()
        stamps.append([SD_CLI_VERSION, str(runtime), stat.st_mtime_ns, stat.st_size])
    if model == "flux3":
        stamps.append([
            "anypaint", inpaint_config.FLUX3_RECIPE_VERSION,
            inpaint_config.FLUX3_CONTEXT, inpaint_config.FLUX3_RESOLUTION,
            inpaint_config.FLUX3_LORA_STRENGTH,
        ])
    if model == "flux3" and upsample_prompt:
        from ..inpaint.upsample import UPSAMPLE_VERSION

        stamps.append(["upsampling", UPSAMPLE_VERSION, inpaint_config.PUP_RUNTIME_VERSION])
        runtime = inpaint_config.pup_cli_path()
        if runtime:
            stat = runtime.stat()
            stamps.append([str(runtime), stat.st_mtime_ns, stat.st_size])
    return stamps


class ImportReview:
    def __init__(self, store: Embed3Store):
        self.store = store

    @staticmethod
    def choices(
        result: Embed3ImportResult, choices: list[Embed3ImportChoice] | None, include_cleanup: bool = False,
    ) -> list[Embed3ImportChoice]:
        selected = choices if choices is not None else [
            Embed3ImportChoice(
                id=entry.id, useAnalysis=entry.analyzed is not None,
                # Inside balloons default to the proposed colour cleanup; outside
                # lettering starts at None because its background is artwork.
                applyCleanup=(
                    include_cleanup and entry.cleanup is not None
                    and entry.kind == "inside_bubble"
                ),
            ) for entry in result.entries
        ]
        if len({choice.id for choice in selected}) != len(selected) or {choice.id for choice in selected} != {entry.id for entry in result.entries}:
            raise ValueError("import choices must contain each proposed entry exactly once")
        # Compositing order is reading order, not the order of requests or job completion.
        by_id = {choice.id: choice for choice in selected}
        return [by_id[entry.id] for entry in result.entries]

    def analyzed_layer(self, token: str, entry: Embed3ImportEntry, proposal: dict) -> Embed3TextLayer:
        if entry.analyzed is not None:
            return entry.analyzed.model_copy(deep=True)
        key = _digest(["analysis", REVIEW_VERSION, token, entry.id])
        target = self.store.import_asset_path(key, "json")
        with _lock_for(target):
            if target.is_file():
                return Embed3TextLayer.model_validate_json(target.read_text(encoding="utf-8"))
            translation = TranslatePageDoc.model_validate(proposal["translation"])
            bubble = next(bubble for bubble in translation.bubbles if bubble.id == entry.id)
            page = self.store.page(translation.pageId)
            box = bubble.box
            px, py = max(8, box.w // 2), max(8, box.h // 2)
            bounds = (max(0, box.x - px), max(0, box.y - py),
                      min(page.width, box.x + box.w + px), min(page.height, box.y + box.h + py))
            detection = bubble.detection
            valid = detection is not None and detection.sourceVersion == self.store.source_version(page.id) and detection.box == box
            text_assets = self.store.detection_assets(detection, "text") if valid else []
            # Outside lettering must fit its own box, not a possibly unrelated balloon.
            pixels = np.asarray(self.store.base_image(page.id))[bounds[1]:bounds[3], bounds[0]:bounds[2]]
            analysis = smart.analyse(
                pixels, bubble, bounds[0], bounds[1],
                self.store.union_detection_masks(text_assets, bounds, page), None,
                line_height=entry.basic.lineHeight,
            )
            layer = smart.fit_text(registry.face(entry.basic.fontId), bubble, analysis)
            layer.id = entry.basic.id
            layer.selections = entry.basic.selections
            layer.name, layer.visible, layer.opacity = entry.basic.name, entry.basic.visible, entry.basic.opacity
            self.store.render_layer(layer)
            _atomic_write(target, layer.model_dump_json())
            return layer

    def cleanup_mask(
        self, entry: Embed3ImportEntry, choice: Embed3ImportChoice, pixels: np.ndarray, proposal: dict,
        *, allow_empty: bool = False,
    ) -> tuple[Embed3SelectionSource, np.ndarray, Embed3SelectionOp | None, list[str]]:
        sources = entry.basic.selections
        source = next((source for source in sources if source.id == choice.maskId), None) if choice.maskId else next(
            (source for kind in ("cleanup", "text", "box") for source in sources if source.kind == kind), None,
        )
        if source is None:
            raise ValueError(f"cleanup mask is unavailable for region {entry.order + 1}")
        mask = raster.selection_mask(pixels, source.selection, self.store.load_mask)
        warnings = []
        if source.kind == "box":
            warnings.append("Box masks can erase artwork; inspect the cleaned preview.")
        if source.kind == "bubble":
            warnings.append("Detected balloon masks may include the outline.")
        if choice.maskGrow:
            size = choice.maskGrow * 2 + 1
            mask = cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))) > 0
        clipped = False
        for bubble in TranslatePageDoc.model_validate(proposal["translation"]).bubbles:
            if bubble.id == entry.id:
                continue
            box = bubble.box
            area = mask[max(0, box.y):max(0, box.y + box.h), max(0, box.x):max(0, box.x + box.w)]
            clipped |= bool(area.any())
            area[:] = False
        if clipped:
            warnings.append("Mask clipped to protect neighboring text regions.")
        if not mask.any():
            if allow_empty:
                warnings.append("Mask is empty after protecting neighboring text regions.")
                return source, mask, None, warnings
            raise ValueError(f"cleanup mask is empty for region {entry.order + 1}")
        selection = self.store.save_mask(mask, 0, 0)
        return source, mask, selection, warnings

    @staticmethod
    def options(choice: Embed3ImportChoice, mode: str) -> dict:
        return generate.inpaint_options(
            mode, seed=choice.seed, prompt=choice.prompt or "", flat_fill=choice.flatFill,
            upsample_prompt=choice.upsamplePrompt,
        )

    def cleanup(
        self, page_id: str, token: str, entry: Embed3ImportEntry, choice: Embed3ImportChoice,
        pixels: np.ndarray, proposal: dict, generate: bool = False, job: Job | None = None,
    ) -> tuple[Embed3FillOp | None, Embed3CleanupState, Embed3FillOp | None]:
        mode = choice.cleanupMode or ("color" if choice.applyCleanup else "none")
        if mode == "none":
            return None, Embed3CleanupState(id=entry.id, status="none"), None
        if choice.cleanupMode is None and entry.cleanup is None:
            raise ValueError(f"cleanup is unavailable for region {entry.order + 1}")
        source, mask, selection, warnings = self.cleanup_mask(entry, choice, pixels, proposal)
        assert selection is not None
        mask_fill = Embed3FillOp(
            id=entry.cleanup.id if entry.cleanup else f"cleanup-{token[:12]}-{entry.id}",
            selection=[selection], bubbleId=entry.id,
        )
        if mode == "color":
            if source.kind == "cleanup" and entry.cleanup is not None:
                color = entry.cleanup.color
            else:
                x, y, w, h = selection.x, selection.y, selection.w, selection.h
                left, top = max(0, x - 8), max(0, y - 8)
                crop = pixels[top:y + h + 8, left:x + w + 8]
                local_mask = mask[top:y + h + 8, left:x + w + 8]
                ring = (cv2.dilate(local_mask.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~local_mask
                values = crop[ring]
                if len(values) < 16:
                    raise ValueError(f"not enough background samples for region {entry.order + 1}; use an inpainting model")
                color = smart.color_hex(smart._dominant(values))
                warnings.append("Detected-color fill replaces all selected pixels with one color.")
            mask_fill.color = color
            return mask_fill, Embed3CleanupState(id=entry.id, status="ready", warnings=warnings), mask_fill
        options = self.options(choice, mode)
        # Hash exact inference pixels, not just a filename or page counter.
        context = inpaint_config.crop_context(mode)
        x, y = max(0, selection.x - context), max(0, selection.y - context)
        right = min(pixels.shape[1], selection.x + selection.w + context)
        bottom = min(pixels.shape[0], selection.y + selection.h + context)
        crop = pixels[y:bottom, x:right]
        crop_mask = mask[y:bottom, x:right]
        signature = [
            "cleanup", REVIEW_VERSION, str(crop.shape), hashlib.sha256(crop.tobytes()).hexdigest(),
            selection.model_dump(mode="json"), mode, options,
        ]

        def cache_path():
            key = _digest([signature, _model_stamp(mode, options["upsamplePrompt"])])
            return key, self.store.import_asset_path(key, "json")

        key, target = cache_path()
        if not target.is_file() and generate:
            if job:
                job.check_cancelled()
            generated = inpaint.remove_mask(crop.copy(), crop_mask.astype(np.uint8) * 255, mode, options)
            if job:
                job.check_cancelled()
            self.store.load_import_proposal(page_id, token)
            if generated.shape != crop.shape or generated.dtype != np.uint8:
                raise ValueError("inpainting returned invalid patch pixels")
            # Store only the replacement extent; context pixels are never painted.
            left, top = selection.x - x, selection.y - y
            rgb = generated[top:top + selection.h, left:left + selection.w]
            alpha = mask[selection.y:selection.y + selection.h, selection.x:selection.x + selection.w].astype(np.uint8) * 255
            rgba = np.dstack((rgb, alpha))
            mask_fill.patch = self.store.save_patch(rgba, selection.x, selection.y, mode, choice.seed)
            # First-use downloads change the model stamp, so publish under the final stamp.
            key, target = cache_path()
            _atomic_write(target, mask_fill.model_dump_json())
        if target.is_file():
            fill = Embed3FillOp.model_validate_json(target.read_text(encoding="utf-8"))
            if fill.patch is None:
                raise ValueError("cached cleanup is missing its patch")
            self.store.load_patch(fill.patch.key)
            fill.id, fill.bubbleId, fill.selection = mask_fill.id, entry.id, [selection]
            return fill, Embed3CleanupState(id=entry.id, status="ready", key=key, warnings=warnings), mask_fill
        return None, Embed3CleanupState(id=entry.id, status="pending", key=key, warnings=warnings), mask_fill

    def resolve(
        self, page_id: str, token: str, choices: list[Embed3ImportChoice] | None,
        remove_raster: bool = False, include_cleanup: bool = False, *, require_ready: bool = False,
    ) -> tuple[dict, Embed3ImportResult, list[Embed3FillOp], list[Embed3CleanupState], list[Embed3FillOp]]:
        proposal, result = self.store.load_import_proposal(page_id, token)
        selected = self.choices(result, choices, include_cleanup)
        base = Embed3PageDoc.model_validate(proposal["baseDocument"])
        if remove_raster:
            base.fills = []
        # Infer on the complete raster layer; opacity is applied once at replay time.
        frozen = base.model_copy(deep=True)
        frozen.rasterOpacity = 1
        pixels = self.store.composite_array(page_id, frozen)
        created, updated, fills, states, masks = [], [], [], [], []
        occupied = np.zeros(pixels.shape[:2], dtype=bool)
        for entry, choice in zip(result.entries, selected):
            if choice.importText:
                layer = self.analyzed_layer(token, entry, proposal) if choice.useAnalysis else entry.basic.model_copy(deep=True)
                index = next((index for index, item in enumerate(base.texts) if item.id == layer.id), None)
                if index is None:
                    base.texts.append(layer)
                    created.append(layer.id)
                else:
                    base.texts[index] = layer
                    updated.append(layer.id)
            fill, state, mask = self.cleanup(page_id, token, entry, choice, pixels, proposal)
            if require_ready and state.status == "pending":
                raise ValueError(f"generate cleanup for region {entry.order + 1} before applying")
            states.append(state)
            if fill:
                fills.append(fill)
            if mask:
                masks.append(mask)
                op = mask.selection[0]
                assert op.mask is not None
                local = self.store.load_mask(op.mask)
                area = occupied[op.y:op.y + op.h, op.x:op.x + op.w]
                if (area & local).any():
                    state.warnings.append("Cleanup masks overlap; later reading-order entries paint on top. Results use the same frozen input.")
                area |= local
        result.document, result.created, result.updated = base, created, updated
        return proposal, result, fills, states, masks

    def preview(
        self, page_id: str, token: str, choices: list[Embed3ImportChoice] | None, show_cleaned: bool,
        remove_raster: bool = False, selected_id: str | None = None, original: bool = False,
        cleanup_opacity: float = 1.0,
    ) -> Embed3ImportPreviewResult:
        proposal, result, fills, states, masks = self.resolve(page_id, token, choices, remove_raster)
        layers = list(result.document.texts)
        if original:
            result.document.texts, result.document.fills = [], []
        elif show_cleaned:
            result.document.fills.extend(fills)
            result.document.rasterOpacity = max(0.0, min(1.0, float(cleanup_opacity)))
        highlight = None
        if selected_id:
            translation = TranslatePageDoc.model_validate(proposal["translation"])
            bubble = next((bubble for bubble in translation.bubbles if bubble.id == selected_id), None)
            if bubble is None:
                raise ValueError("unknown selected import region")
            highlight = [bubble.box.x, bubble.box.y, bubble.box.w, bubble.box.h]
            if not original and not show_cleaned and not any(fill.bubbleId == selected_id for fill in masks):
                entry = next(entry for entry in result.entries if entry.id == selected_id)
                selected = next(choice for choice in self.choices(result, choices) if choice.id == selected_id)
                base = Embed3PageDoc.model_validate(proposal["baseDocument"])
                if remove_raster:
                    base.fills = []
                base.rasterOpacity = 1
                _source, _mask, selection, _warnings = self.cleanup_mask(
                    entry, selected, self.store.composite_array(page_id, base), proposal, allow_empty=True,
                )
                if selection is not None:
                    masks.append(Embed3FillOp(id="highlight", selection=[selection]))
        url = self.store.import_preview(
            page_id, result.document, None if original or show_cleaned else masks, highlight,
        )
        return Embed3ImportPreviewResult(url=url, states=states, layers=layers)

    def generate(
        self, page_id: str, token: str, choices: list[Embed3ImportChoice], remove_raster: bool, job: Job,
    ) -> dict:
        proposal, result = self.store.load_import_proposal(page_id, token)
        selected = self.choices(result, choices)
        base = Embed3PageDoc.model_validate(proposal["baseDocument"])
        if remove_raster:
            base.fills = []
        base.rasterOpacity = 1
        work = [(entry, choice) for entry, choice in zip(result.entries, selected)
                if choice.cleanupMode in inpaint.MODEL_IDS]
        job.progress(0, len(work))
        with generate.generation_lock:
            job.check_cancelled()
            self.store.load_import_proposal(page_id, token)
            pixels = self.store.composite_array(page_id, base)
            for index, (entry, choice) in enumerate(work):
                job.check_cancelled()
                job.progress(index, current=f"Region {entry.order + 1} · {choice.cleanupMode}")
                self.cleanup(page_id, token, entry, choice, pixels, proposal, generate=True, job=job)
                job.progress(index + 1)
            self.store.load_import_proposal(page_id, token)
        job.message = "Cleanup results ready"
        return {"pageId": page_id, "generated": len(work)}
