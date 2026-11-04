from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import patch_api
from app.comfy import ComfyError, CropPlan, nearest_bucket, workflow_prompt


@pytest.fixture()
def client() -> TestClient:
    return TestClient(patch_api.app)


def test_plan_pads_the_selection_to_a_kontext_bucket(client: TestClient) -> None:
    response = client.post(
        "/api/patch/plan",
        json={"box": {"x": 400, "y": 300, "w": 300, "h": 500}, "pageWidth": 1200, "pageHeight": 2000},
    )
    assert response.status_code == 200
    plan = response.json()
    crop, inner = plan["crop"], plan["inner"]
    bucket_w, bucket_h = nearest_bucket(300, 500)
    assert abs((crop["w"] / crop["h"]) - (bucket_w / bucket_h)) < 0.02
    assert crop["x"] <= 400 and crop["y"] <= 300
    assert crop["x"] + crop["w"] >= 700 and crop["y"] + crop["h"] >= 800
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


def test_remove_returns_raw_patch_pixels(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_remove(self, image: Image.Image, plan: CropPlan, *, job_id, check_cancel=None, prompt=None):
        seen.update(size=image.size, mode=image.mode, plan=plan, prompt=prompt)
        return Image.new("RGB", (plan.inner_w, plan.inner_h), (12, 34, 56))

    monkeypatch.setattr(patch_api.ComfyClient, "remove_text", fake_remove)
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
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["width"], body["height"], body["channels"]) == (6, 4, 3)
    assert body["prompt"] == "erase the speech bubble"
    patch = Image.frombytes("RGB", (6, 4), base64.b64decode(body["patch"]))
    assert patch.getpixel((0, 0)) == (12, 34, 56)
    assert seen["size"] == (12, 8)
    assert seen["prompt"] == "erase the speech bubble"


def test_remove_keeps_grayscale_documents_grayscale(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_remove(self, image: Image.Image, plan: CropPlan, *, job_id, check_cancel=None, prompt=None):
        assert image.mode == "L"
        return Image.new("RGB", (plan.inner_w, plan.inner_h), (200, 200, 200))

    monkeypatch.setattr(patch_api.ComfyClient, "remove_text", fake_remove)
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


def test_remove_reports_comfy_errors(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(self, image, plan, *, job_id, check_cancel=None, prompt=None):
        raise ComfyError("ComfyUI did not finish in time")

    monkeypatch.setattr(patch_api.ComfyClient, "remove_text", failing)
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
    assert response.status_code == 502
    assert "did not finish" in response.json()["detail"]


def test_health_carries_the_workflow_prompt(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patch_api.ComfyClient, "probe", lambda self: (True, None, "ComfyUI ready"))
    body = client.get("/api/patch/health").json()
    assert body["ok"] is True
    assert 0.0 <= body["padding"] <= 0.5
    assert body["prompt"]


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
    from app.comfy import load_workflow
    from app.embed_config import DEFAULT_WORKFLOW

    api = load_workflow(DEFAULT_WORKFLOW)
    assert workflow_prompt(api).startswith("Remove textual information")
