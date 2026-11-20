from __future__ import annotations

import base64
import io
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main, patch_api
from app.embed3.generate import inpaint_options
from app.inpaint import config, flux3, registry, sd_cpp
from app.inpaint.download import FLUX3_FILES


def test_workflow_assets_are_the_supported_gguf_components_and_outpaint_lora():
    # stable-diffusion.cpp detects FLUX.3 by separate q_proj/k_proj/v_proj tensor
    # names; the ComfyUI int8-convrot single file uses fused qkv and fails
    # get_sd_version(), so the transformer must be the author's GGUF conversion.
    assert [(item.repo, item.filename) for item in FLUX3_FILES] == [
        ("leejet/flux-3-image-klein-GGUF", "flux3-image-klein-Q4_K.gguf"),
        ("black-forest-labs/flux-3-image-klein-comfy", "vae/flux2-vae.safetensors"),
        (
            "black-forest-labs/flux-3-image-klein-comfy",
            "text_encoders/qwen3vl_4b_int8_convrot.safetensors",
        ),
        ("ausboss/FLUX-3-Image-Klein-Outpaint-LoRA", "flux-3-image-klein-outpaint.safetensors"),
    ]


def test_crop_preserves_aspect_ratio_and_grays_only_the_selection():
    image = np.full((1200, 1800, 3), 210, np.uint8)
    mask = np.zeros(image.shape[:2], np.uint8)
    mask[450:550, 700:900] = 255
    crop = flux3.prepare(image, mask)
    assert crop is not None
    assert crop.bounds == (540, 290, 1060, 710)
    height, width = crop.reference.shape[:2]
    assert width % 16 == height % 16 == 0
    assert width * height == pytest.approx(1024**2, rel=0.03)
    assert width / height == pytest.approx(520 / 420, rel=0.02)
    selected = cv2.resize(crop.mask, (width, height), interpolation=cv2.INTER_NEAREST) > 0
    assert np.all(crop.reference[selected] == 128)
    assert np.all(crop.reference[~selected] == 210)
    assert np.all(image == 210)


def test_compositing_corrects_color_drift_without_painting_context_or_holes():
    image = np.full((500, 600, 3), [170, 190, 210], np.uint8)
    mask = np.zeros(image.shape[:2], np.uint8)
    cv2.circle(mask, (300, 250), 90, 255, -1)
    cv2.circle(mask, (300, 250), 20, 0, -1)
    crop = flux3.prepare(image, mask)
    assert crop is not None
    generated = crop.source.copy().astype(np.int16)
    generated += np.array([10, -5, 15], np.int16)
    generated[crop.mask > 0] = [40, 50, 60]
    result = flux3.composite(image, crop, generated.astype(np.uint8))
    assert np.array_equal(result[mask == 0], image[mask == 0])
    assert np.all(result[mask > 0] == [30, 55, 45])
    assert np.array_equal(result[250, 300], image[250, 300])


def test_empty_selection_and_mismatched_mask():
    image = np.zeros((64, 64, 3), np.uint8)
    assert flux3.prepare(image, np.zeros((64, 64), np.uint8)) is None
    with pytest.raises(ValueError, match="dimensions differ"):
        flux3.prepare(image, np.zeros((32, 32), np.uint8))


def test_flux3_uses_one_region_not_shared_tiles(monkeypatch):
    calls = []

    class Model:
        def run(self, image, mask, options):
            calls.append((image.shape, int((mask > 0).sum()), options))
            return image.copy()

    monkeypatch.setattr(registry, "get_model", lambda _: Model())
    image = np.zeros((1100, 1300, 3), np.uint8)
    mask = np.zeros(image.shape[:2], np.uint8)
    mask[50:1000, 50:1200] = 255
    registry.remove_mask(image, mask, "flux3", {"flatFill": False, "tileSize": 256})
    assert len(calls) == 1
    assert calls[0][:2] == (image.shape, 950 * 1150)


def test_flux3_uniform_prefill_can_be_disabled(monkeypatch):
    calls = []

    class Model:
        def run(self, image, mask, options):
            calls.append(True)
            return image.copy()

    monkeypatch.setattr(registry, "get_model", lambda _: Model())
    image = np.full((200, 200, 3), 255, np.uint8)
    image[90:110, 90:110] = 0
    mask = np.zeros(image.shape[:2], np.uint8)
    mask[80:120, 80:120] = 255
    result = registry.remove_mask(image, mask, "flux3")
    assert not calls and np.all(result == 255)
    registry.remove_mask(image, mask, "flux3", {"flatFill": False})
    assert calls == [True]


@pytest.mark.parametrize("options, message", [
    ({"strength": 0.8}, "full denoising"),
    ({"guidanceScale": 3.5}, "CFG 1"),
])
def test_incompatible_legacy_flux3_settings_fail_explicitly(options, message):
    with pytest.raises(ValueError, match=message):
        sd_cpp.SdCppModel("flux3")._run_flux3(
            Path("sd-cli.exe"), [], np.zeros((16, 16, 3), np.uint8),
            np.ones((16, 16), np.uint8) * 255, options,
        )


def test_upsampling_defaults_and_options_are_model_specific():
    assert inpaint_options("flux3")["upsamplePrompt"] is False
    assert inpaint_options("flux3", upsample_prompt=True)["upsamplePrompt"] is True
    assert inpaint_options("flux2", upsample_prompt=True)["upsamplePrompt"] is False
    assert config.crop_context("flux3") == 160
    assert config.crop_context("flux2") == 128


def test_review_cache_tracks_lora_and_recipe_changes(monkeypatch, tmp_path):
    from app.embed3.review import _model_stamp

    monkeypatch.setattr("app.inpaint.config.model_dir", lambda: tmp_path)
    initial = _model_stamp("flux3")
    lora = FLUX3_FILES[-1].local_path()
    lora.parent.mkdir(parents=True)
    lora.write_bytes(b"new lora")
    changed = _model_stamp("flux3")
    assert changed != initial
    monkeypatch.setattr(config, "FLUX3_RECIPE_VERSION", config.FLUX3_RECIPE_VERSION + 1)
    assert _model_stamp("flux3") != changed


@pytest.mark.parametrize("enabled", [False, True])
def test_cli_prefetch_makes_upsampler_explicit(monkeypatch, enabled):
    from app.inpaint import __main__ as cli

    calls = []
    monkeypatch.setattr(cli, "download", lambda models, **kwargs: calls.append((models, kwargs)))
    args = ["inpaint", "--model", "flux3", "--download"]
    if enabled:
        args.append("--upsample-prompt")
    monkeypatch.setattr("sys.argv", args)
    cli.main()
    assert calls == [(("flux3",), {"upsample_prompt": enabled})]


@pytest.mark.parametrize("enabled", [False, True])
def test_png_api_forwards_optional_upsampling(monkeypatch, enabled):
    from app import inpaint_api

    seen = []

    def infer(image, mask, model, options):
        seen.append(options["upsamplePrompt"])
        return image

    monkeypatch.setattr(inpaint_api, "remove_mask", infer)
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16)).save(buffer, "PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode()
    body = {"image": encoded, "mask": encoded, "model": "flux3"}
    if enabled:
        body["upsamplePrompt"] = True
    response = TestClient(main.app).post("/api/inpaint/remove", json=body)
    assert response.status_code == 200, response.text
    assert seen == [enabled]


def test_photoshop_shape_and_upsampling_reach_inference(monkeypatch):
    seen = []

    def infer(image, mask, model, options):
        seen.append((mask.copy(), options))
        return image

    monkeypatch.setattr(patch_api.inpaint, "remove_mask", infer)
    selected = np.array([[0, 255], [255, 0]], dtype=np.uint8)
    response = TestClient(patch_api.create_app()).post("/api/patch/remove", json={
        "cropWidth": 4, "cropHeight": 4, "inner": {"x": 1, "y": 1, "w": 2, "h": 2},
        "image": base64.b64encode(bytes(4 * 4 * 3)).decode(),
        "mask": base64.b64encode(selected.tobytes()).decode(),
        "model": "flux3", "upsamplePrompt": True,
    })
    assert response.status_code == 200, response.text
    expected = np.zeros((4, 4), np.uint8)
    expected[1:3, 1:3] = selected
    assert np.array_equal(seen[0][0], expected)
    assert seen[0][1]["upsamplePrompt"] is True


@pytest.mark.parametrize("mask", ["???", "", "AA==", "AAAAAA=="])
def test_photoshop_invalid_masks_are_rejected(mask):
    response = TestClient(patch_api.create_app()).post("/api/patch/remove", json={
        "cropWidth": 4, "cropHeight": 4, "inner": {"x": 1, "y": 1, "w": 2, "h": 2},
        "image": base64.b64encode(bytes(4 * 4 * 3)).decode(), "mask": mask,
    })
    assert response.status_code == 422


def test_photoshop_flux3_crop_has_workflow_context():
    response = TestClient(patch_api.create_app()).post("/api/patch/plan", json={
        "box": {"x": 300, "y": 300, "w": 200, "h": 100},
        "pageWidth": 1000, "pageHeight": 1000, "model": "flux3",
    })
    assert response.status_code == 200
    assert response.json()["crop"] == {"x": 140, "y": 140, "w": 520, "h": 420}
