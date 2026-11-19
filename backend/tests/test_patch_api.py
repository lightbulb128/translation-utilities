from __future__ import annotations

import base64
from pathlib import Path

import pytest
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app import patch_api
from app.inpaint.registry import InpaintUnavailable, ModelOption
from app.inpaint.sd_cpp import InpaintRuntimeError


@pytest.fixture()
def client() -> TestClient:
    return TestClient(patch_api.app)


def test_plan_keeps_source_geometry_and_shared_context(client: TestClient) -> None:
    response = client.post(
        "/api/patch/plan",
        json={"box": {"x": 400, "y": 300, "w": 300, "h": 500}, "pageWidth": 1200, "pageHeight": 2000},
    )
    assert response.status_code == 200
    plan = response.json()
    crop, inner = plan["crop"], plan["inner"]
    assert crop == {"x": 272, "y": 172, "w": 556, "h": 756}
    assert plan["context"] == 128 and plan["padding"] == 0
    assert inner == {"x": 400, "y": 300, "w": 300, "h": 500}


def test_plan_rejects_a_selection_outside_the_page(client: TestClient) -> None:
    response = client.post(
        "/api/patch/plan",
        json={"box": {"x": 900, "y": 10, "w": 300, "h": 100}, "pageWidth": 1000, "pageHeight": 1000},
    )
    assert response.status_code == 422


def test_remove_rejects_a_pixel_payload_of_the_wrong_size(client: TestClient) -> None:
    response = client.post(
        "/api/patch/remove",
        json={
            "cropWidth": 10,
            "cropHeight": 10,
            "inner": {"x": 0, "y": 0, "w": 4, "h": 4},
            "channels": 3,
            "image": base64.b64encode(b"\x00" * 10).decode("ascii"),
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize("model", ["lama", "aot", "rorem", "flux2", "flux3"])
def test_remove_returns_raw_patch_pixels(client: TestClient, monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    seen: dict[str, object] = {}

    def fake_remove(image, mask, model_id, options):
        seen.update(shape=image.shape, mask=mask, model=model_id, options=options)
        expected = np.zeros((8, 12), dtype=np.uint8)
        expected[1:5, 2:8] = 255
        assert np.array_equal(mask, expected)
        assert image.dtype == np.uint8 and np.all(image == 255)
        result = image.copy()
        result[mask > 0] = (12, 34, 56)
        return result

    monkeypatch.setattr(patch_api.inpaint, "remove_mask", fake_remove)
    crop = Image.new("RGB", (12, 8), (255, 255, 255))
    response = client.post(
        "/api/patch/remove",
        json={
            "cropWidth": 12,
            "cropHeight": 8,
            "inner": {"x": 2, "y": 1, "w": 6, "h": 4},
            "channels": 3,
            "image": base64.b64encode(crop.tobytes()).decode("ascii"),
            "prompt": "erase the speech bubble",
            "model": model,
            "seed": 42,
            "flatFill": False,
            "tileSize": 768,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["width"], body["height"], body["channels"]) == (6, 4, 3)
    assert body["model"] == model and body["seed"] == 42
    assert body["prompt"] == ("erase the speech bubble" if model in ("rorem", "flux2", "flux3") else "")
    patch = Image.frombytes("RGB", (6, 4), base64.b64decode(body["patch"]))
    assert patch.getpixel((0, 0)) == (12, 34, 56)
    assert seen["shape"] == (8, 12, 3)
    assert seen["model"] == model
    assert seen["options"]["seed"] == 42 and seen["options"]["flatFill"] is False
    assert seen["options"]["tileSize"] == 768


def test_remove_keeps_grayscale_documents_grayscale(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_remove(image, mask, model_id, options):
        assert image.shape == (6, 6, 3) and np.all(image == 255)
        assert model_id == "lama" and options["seed"] == 0 and options["flatFill"] is True
        assert options["tileSize"] == 512
        return np.full_like(image, 200)

    monkeypatch.setattr(patch_api.inpaint, "remove_mask", fake_remove)
    crop = Image.new("L", (6, 6), 255)
    response = client.post(
        "/api/patch/remove",
        json={
            "cropWidth": 6,
            "cropHeight": 6,
            "inner": {"x": 0, "y": 0, "w": 3, "h": 3},
            "channels": 1,
            "image": base64.b64encode(crop.tobytes()).decode("ascii"),
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["channels"] == 1
    patch = Image.frombytes("L", (3, 3), base64.b64decode(body["patch"]))
    assert patch.getpixel((0, 0)) == 200


@pytest.mark.parametrize("error, status", [
    (InpaintUnavailable("model packages missing"), 503),
    (InpaintRuntimeError("model did not finish in time"), 502),
    (RuntimeError("out of memory"), 503),
    (ValueError("invalid mask"), 422),
])
def test_remove_reports_model_errors(client: TestClient, monkeypatch: pytest.MonkeyPatch, error: Exception, status: int) -> None:
    def failing(*args):
        raise error

    monkeypatch.setattr(patch_api.inpaint, "remove_mask", failing)
    crop = Image.new("RGB", (4, 4), (0, 0, 0))
    response = client.post(
        "/api/patch/remove",
        json={
            "cropWidth": 4,
            "cropHeight": 4,
            "inner": {"x": 0, "y": 0, "w": 4, "h": 4},
            "channels": 3,
            "image": base64.b64encode(crop.tobytes()).decode("ascii"),
        },
    )
    assert response.status_code == status
    assert str(error) in response.json()["detail"]


def test_health_carries_lazy_model_options_and_defaults(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patch_api.inpaint, "model_options", lambda: [
        ModelOption("lama", "LaMa", True, False, False, False),
        ModelOption("aot", "AOT", True, True, False, False),
        ModelOption("rorem", "RORem", False, False, False, True, "runtime missing"),
        ModelOption("flux2", "FLUX.2", True, True, False, True),
        ModelOption("flux3", "FLUX.3", True, True, False, True),
    ])
    monkeypatch.setattr(patch_api.inpaint, "get_model", lambda *args: pytest.fail("health must not load a model"))
    body = client.get("/api/patch/health").json()
    assert body["ok"] is True
    assert body["engine"] == "local-inpaint" and body["protocolVersion"] == 4
    assert body["defaultModel"] == "lama" and body["padding"] == 0
    assert {model["id"] for model in body["models"]} == {"lama", "aot", "rorem", "flux2", "flux3"}
    assert body["models"][2]["detail"] == "runtime missing"
    assert body["prompts"]["rorem"] and body["prompts"]["flux2"] and body["prompts"]["flux3"]
    assert "comfyUrl" not in body and "workflowError" not in body


def test_mark_appends_to_the_trace_file(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trace = tmp_path / "comfy-patch-trace.log"
    monkeypatch.setattr(patch_api, "TRACE_PATH", trace)
    assert client.post("/api/patch/mark", json={"step": "getPixels call"}).status_code == 200
    assert client.post("/api/patch/mark", json={"step": "place patch done"}).status_code == 200
    lines = trace.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0].endswith("  getPixels call")
    assert lines[1].endswith("  place patch done")


def test_workflow_prompt_follows_the_flux_conditioning_chain() -> None:
    from app.comfy import load_workflow, workflow_prompt
    from app.embed_config import DEFAULT_WORKFLOW

    api = load_workflow(DEFAULT_WORKFLOW)
    assert workflow_prompt(api).startswith("Remove textual information")


@pytest.mark.parametrize("box, padding, expected", [
    ({"x": 0, "y": 0, "w": 20, "h": 30}, 0, {"x": 0, "y": 0, "w": 148, "h": 158}),
    ({"x": 980, "y": 1970, "w": 20, "h": 30}, 0, {"x": 852, "y": 1842, "w": 148, "h": 158}),
    ({"x": 300, "y": 400, "w": 400, "h": 500}, 0.4, {"x": 100, "y": 200, "w": 800, "h": 900}),
])
def test_plan_clips_context_to_page_and_honors_extra_padding(client: TestClient, box: dict, padding: float, expected: dict) -> None:
    response = client.post("/api/patch/plan", json={"box": box, "pageWidth": 1000, "pageHeight": 2000, "padding": padding})
    assert response.status_code == 200
    assert response.json()["crop"] == expected
    assert response.json()["inner"] == box


def remove_payload(**overrides) -> dict:
    return {
        "cropWidth": 4, "cropHeight": 4, "channels": 3,
        "inner": {"x": 0, "y": 0, "w": 4, "h": 4},
        "image": base64.b64encode(bytes(4 * 4 * 3)).decode("ascii"),
        **overrides,
    }


@pytest.mark.parametrize("overrides", [
    {"model": "comfy"},
    {"channels": 2},
    {"seed": -1},
    {"seed": 2147483648},
    {"tileSize": 0},
    {"tileSize": 513},
    {"tileSize": 2048},
    {"image": "not-base64!"},
    {"inner": {"x": -1, "y": 0, "w": 2, "h": 2}},
    {"inner": {"x": 2, "y": 0, "w": 4, "h": 4}},
    {"cropWidth": 6000, "cropHeight": 6000},
])
def test_remove_rejects_invalid_requests_before_inference(client: TestClient, monkeypatch: pytest.MonkeyPatch, overrides: dict) -> None:
    monkeypatch.setattr(patch_api.inpaint, "remove_mask", lambda *args: pytest.fail("invalid inputs must not run a model"))
    assert client.post("/api/patch/remove", json=remove_payload(**overrides)).status_code == 422


@pytest.mark.parametrize("model", ["rorem", "flux2", "flux3"])
def test_remove_uses_shared_generative_prompt_defaults(client: TestClient, monkeypatch: pytest.MonkeyPatch, model: str) -> None:
    options = {}

    def infer(image, mask, model_id, settings):
        options.update(settings)
        return image.copy()

    monkeypatch.setattr(patch_api.inpaint, "remove_mask", infer)
    response = client.post("/api/patch/remove", json=remove_payload(model=model, prompt="  "))
    assert response.status_code == 200
    expected = {
        "rorem": patch_api.config.DEFAULT_ROREM_PROMPT,
        "flux2": patch_api.config.DEFAULT_FLUX_PROMPT,
        "flux3": patch_api.config.DEFAULT_FLUX3_PROMPT,
    }[model]
    assert response.json()["prompt"] == options["prompt"] == expected


@pytest.mark.parametrize("result", [np.zeros((2, 2, 3), np.uint8), np.zeros((4, 4, 3), np.float32)])
def test_remove_rejects_invalid_model_output(client: TestClient, monkeypatch: pytest.MonkeyPatch, result: np.ndarray) -> None:
    monkeypatch.setattr(patch_api.inpaint, "remove_mask", lambda *args: result)
    response = client.post("/api/patch/remove", json=remove_payload())
    assert response.status_code == 502
    assert "invalid patch pixels" in response.json()["detail"]


def test_no_available_models_are_reported_without_breaking_health(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patch_api.inpaint, "model_options", lambda: [
        ModelOption("lama", "LaMa", False, False, False, False, "torch missing"),
    ])
    body = client.get("/api/patch/health").json()
    assert body["ok"] is False and "No inpainting model" in body["message"]


def test_plan_rejects_crop_limits(client: TestClient) -> None:
    response = client.post("/api/patch/plan", json={
        "box": {"x": 0, "y": 0, "w": 6000, "h": 6000}, "pageWidth": 6000, "pageHeight": 6000,
    })
    assert response.status_code == 422
    assert "too large" in response.json()["detail"]
