from __future__ import annotations

import base64
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.inpaint import config, sd_cpp, sd_server
from app.inpaint.download import FLUX2_FILES, FLUX3_FILES


def _write_weights(monkeypatch, tmp_path) -> Path:
    monkeypatch.setenv("VISION_MODEL_DIR", str(tmp_path))
    for item in (*FLUX3_FILES, *FLUX2_FILES):
        path = item.local_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(item.filename.encode())
    return tmp_path


def _png(shape=(32, 32), value=200) -> np.ndarray:
    image = np.full((shape[0], shape[1], 3), value, np.uint8)
    image[4:12, 4:12] = 10
    return image


class Response:
    def __init__(self, status: int, body=None, text: str | None = None):
        self.status_code = status
        self._body = body
        self.text = text if text is not None else json.dumps(body if body is not None else {})

    def json(self):
        return self._body


class FakeServer:
    """Stands in for the resident server's HTTP surface."""

    def __init__(self, polls: list[dict] | None = None):
        self.loads: list[dict] = []
        self.requests: list[tuple[str, dict | None]] = []
        self.submits: list[dict] = []
        self.cancelled: list[str] = []
        self.polls = list(polls if polls is not None else [{"status": "completed"}])
        self.image = _png()
        self.submit_status = 202
        self.submit_text = ""
        self.recipe: str | None = None
        self.refreshes = 0

    def client(self, session, read: float = 60.0):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def post(self, path: str, json=None, **kwargs):  # noqa: A002 - mirrors httpx
        self.requests.append((path, json))
        if path.endswith("/models/refresh"):
            self.refreshes += 1
            return Response(200, {"errors": []})
        if path.endswith("/models/load"):
            self.loads.append(json)
            self.recipe = json["recipe"]
            return Response(200, {"state": "ready", "already_loaded": len(self.loads) > 1})
        if path.endswith("/models/unload"):
            self.recipe = None
            return Response(200, {"state": "empty"})
        if path.endswith("/img_gen"):
            if self.submit_status != 202:
                return Response(self.submit_status, {"error": "nope"}, text=self.submit_text)
            self.submits.append(json)
            return Response(202, {"id": "job_1", "status": "queued"})
        if path.endswith("/cancel"):
            self.cancelled.append(path)
            return Response(200, {"status": "cancelled"})
        raise AssertionError(f"unexpected POST {path}")

    def get(self, path: str, **kwargs):
        if path.endswith("/models/status"):
            return Response(200, {"state": "ready" if self.recipe else "empty", "recipe": self.recipe})
        if "/jobs/" in path:
            step = self.polls.pop(0) if len(self.polls) > 1 else self.polls[0]
            if step.get("status") == "completed":
                ok, buffer = cv2.imencode(".png", self.image)
                encoded = base64.b64encode(buffer.tobytes()).decode()
                step = {"status": "completed", "result": {"images": [{"b64_json": encoded}]}}
            return Response(200, step)
        raise AssertionError(f"unexpected GET {path}")


@pytest.fixture
def weights(monkeypatch, tmp_path):
    _write_weights(monkeypatch, tmp_path)
    session = sd_server._Session(port=1, root=tmp_path / "inpaint" / "sd-server", process=None)
    monkeypatch.setattr(sd_server, "_session", session)
    monkeypatch.setattr(sd_server, "ensure_session", lambda: session)
    return tmp_path


def _install(fake: FakeServer, monkeypatch):
    monkeypatch.setattr(sd_server, "_client", fake.client)
    return sd_server._session


def test_selection_exposes_weights_under_server_categories(weights):
    slots, lora = sd_server.selection("flux3")
    root = config.inpaint_dir() / "sd-server"
    assert slots == {
        "diffusion_model": "diffusion_models/flux3-image-klein-Q4_K.gguf",
        "vae": "vae/flux2-vae.safetensors",
        "llm": "text_encoders/qwen3vl_4b_int8_convrot.safetensors",
    }
    assert lora == "flux-3-image-klein-outpaint.safetensors"
    for relative in (*slots.values(), f"loras/{lora}"):
        assert (root / relative).is_file()
    assert sd_server.selection("flux3") == (slots, lora)


def test_selection_relinks_a_replaced_weight(weights):
    slots, _ = sd_server.selection("flux3")
    linked = config.inpaint_dir() / "sd-server" / slots["vae"]
    source = FLUX3_FILES[1].local_path()
    source.write_bytes(b"new weights")  # replaces the inode, not the contents
    sd_server.selection("flux3")
    assert linked.read_bytes() == b"new weights"


def test_flux3_payload_uses_a_structured_lora(weights):
    body = sd_server.payload("flux3", _png(), None, "instruction scene", {"seed": 5})
    assert "<lora:" not in body["prompt"]
    assert body["prompt"] == "instruction scene"
    assert body["lora"] == [
        {"path": "flux-3-image-klein-outpaint.safetensors", "multiplier": config.FLUX3_LORA_STRENGTH}
    ]
    assert body["strength"] == 1.0
    assert body["ref_images"] and "init_image" not in body and "mask_image" not in body
    assert body["ref_image_args"] == "resize_before_vae=false"
    assert body["sample_params"]["scheduler"] == "simple"
    assert body["sample_params"]["sample_steps"] == config.FLUX3_STEPS
    assert body["sample_params"]["flow_shift"] == config.FLUX3_FLOW_SHIFT
    assert body["sample_params"]["guidance"] == {"txt_cfg": 1.0, "img_cfg": 1.0}
    assert body["seed"] == 5 and body["output_format"] == "png"


def test_flux2_payload_sends_init_mask_and_reference(weights):
    mask = np.zeros((32, 32), np.uint8)
    mask[8:20, 8:20] = 255
    body = sd_server.payload("flux2", _png(), mask, "erase the letters", {})
    assert body["init_image"] and body["mask_image"] and len(body["ref_images"]) == 1
    assert "lora" not in body
    assert body["sample_params"]["scheduler"] == "flux2"
    assert body["sample_params"]["sample_steps"] == config.FLUX2_STEPS
    # 4 steps at 0.8 keeps every step, so the effective strength rounds to full.
    assert body["strength"] == pytest.approx(1.0, abs=1e-6)
    assert body["seed"] == -1


def test_run_job_reports_server_progress_to_the_terminal_bar(weights, monkeypatch):
    fake = FakeServer([
        {
            "status": "generating",
            "progress": {
                "stage": "sampling", "detail": "", "completed": 2, "total": 4,
                "unit": "steps", "stage_elapsed_ms": 2000,
            },
        },
        {"status": "completed"},
    ])
    _install(fake, monkeypatch)
    reported: list[tuple] = []
    monkeypatch.setattr(sd_server.pipeline, "report_progress", lambda *args: reported.append(args))

    sd_server.generate("flux3", _png(), None, "scene", {})

    assert ("loading flux3",) in reported
    assert ("sampling", "", 2, 4, "steps") in reported


def test_generate_reuses_the_resident_model_and_reloads_a_switch(weights, monkeypatch):
    fake = FakeServer()
    session = _install(fake, monkeypatch)

    sd_server.generate("flux3", _png(), None, "scene", {})
    assert fake.loads[0]["recipe"] == "flux3-klein"
    assert fake.loads[0]["models"]["diffusion_model"].endswith("flux3-image-klein-Q4_K.gguf")
    assert session.loaded == "flux3"

    sd_server.generate("flux3", _png(), None, "scene", {})
    assert len(fake.loads) == 1, "a resident model must not be reloaded"

    sd_server.generate("flux2", _png(), np.zeros((32, 32), np.uint8), "scene", {})
    assert [load["recipe"] for load in fake.loads] == ["flux3-klein", "flux2-klein-4b"]


def test_a_server_another_process_left_on_flux3_is_adopted_without_reloading(weights, monkeypatch):
    fake = FakeServer()
    fake.recipe = "flux3-klein"
    session = _install(fake, monkeypatch)
    assert session.loaded is None
    sd_server.generate("flux3", _png(), None, "scene", {})
    assert fake.loads == []
    assert session.loaded == "flux3"


def test_new_weight_links_are_published_with_a_catalog_refresh(weights, monkeypatch):
    """Links are created after the server started, so its catalog must be rescanned."""
    fake = FakeServer()
    session = _install(fake, monkeypatch)
    sd_server.generate("flux3", _png(), None, "scene", {})
    assert fake.refreshes == 1
    assert [path for path, _ in fake.requests if path.endswith("/models/refresh")]
    sd_server.generate("flux3", _png(), None, "scene", {})
    assert fake.refreshes == 1, "known files must not be rescanned on every request"


def test_generate_retries_once_when_the_context_was_unloaded(weights, monkeypatch):
    fake = FakeServer()
    session = _install(fake, monkeypatch)
    session.loaded = "flux3"
    calls = {"n": 0}
    original = fake.post

    def submit(path, json=None, **kwargs):  # noqa: A002
        if path.endswith("/img_gen"):
            calls["n"] += 1
            if calls["n"] == 1:
                return Response(503, {"code": "model_not_loaded"}, text="model_not_loaded")
        return original(path, json=json, **kwargs)

    monkeypatch.setattr(fake, "post", submit)
    sd_server.generate("flux3", _png(), None, "scene", {})
    assert [load["recipe"] for load in fake.loads] == ["flux3-klein"]


def test_job_failure_reports_the_server_message(weights, monkeypatch):
    fake = FakeServer([{"status": "failed", "error": {"code": "generation_failed", "message": "out of memory"}}])
    _install(fake, monkeypatch)
    with pytest.raises(sd_server.SdServerError, match="out of memory"):
        sd_server.generate("flux3", _png(), None, "scene", {})


def test_job_timeout_cancels_and_reports(weights, monkeypatch):
    fake = FakeServer([{"status": "generating"}])
    _install(fake, monkeypatch)
    monkeypatch.setattr(sd_server, "JOB_POLL", 0.01)
    with pytest.raises(sd_server.SdServerError, match="did not finish"):
        sd_server.generate("flux3", _png(), None, "scene", {"timeout": 0.05})
    assert fake.cancelled == ["/sdcpp/v1/jobs/job_1/cancel"]


def test_rejected_submission_reports_the_status(weights, monkeypatch):
    fake = FakeServer()
    fake.submit_status = 400
    fake.submit_text = "invalid size"
    _install(fake, monkeypatch)
    with pytest.raises(sd_server.SdServerError, match="invalid size"):
        sd_server.generate("flux3", _png(), None, "scene", {})


def test_small_model_unload_leaves_the_resident_flux_alone(weights, monkeypatch):
    fake = FakeServer()
    session = _install(fake, monkeypatch)
    session.loaded = "flux3"
    sd_server.unload("lama")
    sd_server.unload("aot")
    assert fake.requests == [] and session.loaded == "flux3"


def test_unload_all_stops_the_owned_server(weights, monkeypatch):
    fake = FakeServer()

    class Process:
        pid = 1234
        terminated = False
        killed = False

        def poll(self):
            return 0 if self.terminated else None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.killed = True

    process = Process()
    session = sd_server._Session(port=1, root=weights / "inpaint" / "sd-server", process=process)
    monkeypatch.setattr(sd_server, "_client", fake.client)
    monkeypatch.setattr(sd_server, "_session", session)
    sd_server.unload(None)
    assert [path for path, _ in fake.requests] == ["/sdcpp/v1/models/unload"]
    assert process.terminated and sd_server._session is None


def test_status_is_cheap_and_reports_no_server(weights, monkeypatch):
    monkeypatch.setattr(sd_server, "_session", None)
    monkeypatch.setattr(sd_server, "_status_cache", None)
    monkeypatch.setattr(sd_server, "_adopt", lambda: None)
    assert sd_server.status() == {"server": False, "port": None, "resident": None}


def test_flux3_uses_the_resident_server_instead_of_the_cli(weights, monkeypatch):
    seen = {}

    def generate(model, image, mask, prompt, options):
        seen.update(model=model, shape=image.shape, mask=mask, prompt=prompt)
        return image.copy()

    monkeypatch.setattr(sd_server, "generate", generate)
    monkeypatch.setattr(sd_server, "available", lambda: True)
    monkeypatch.setattr(sd_cpp.subprocess, "run", lambda *a, **k: pytest.fail("CLI must not run"))
    source = np.full((200, 260, 3), 210, np.uint8)
    mask = np.zeros((200, 260), np.uint8)
    mask[80:120, 100:160] = 255
    result = sd_cpp.SdCppModel("flux3").run(source, mask, {"prompt": "clean scene"})
    assert seen["model"] == "flux3" and seen["mask"] is None
    assert seen["prompt"] == f"{config.FLUX3_INSTRUCTION} Scene: clean scene"
    assert np.array_equal(result[mask == 0], source[mask == 0])


def test_flux2_uses_the_resident_server_for_aligned_crops(weights, monkeypatch):
    seen = {}

    def generate(model, image, mask, prompt, options):
        seen.update(shape=image.shape, mask=mask.sum(), prompt=prompt)
        return image.copy()

    monkeypatch.setattr(sd_server, "generate", generate)
    monkeypatch.setattr(sd_server, "available", lambda: True)
    source = np.full((100, 130, 3), 200, np.uint8)
    mask = np.zeros((100, 130), np.uint8)
    mask[20:60, 30:90] = 255
    sd_cpp.SdCppModel("flux2").run(source, mask, {})
    assert seen["shape"] == (96, 128, 3)
    assert seen["prompt"] == config.DEFAULT_FLUX_PROMPT


def test_flux_models_fall_back_to_the_cli_without_sd_server(monkeypatch, tmp_path):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        output = Path(command[command.index("--output") + 1])
        cv2.imwrite(str(output), np.full((48, 64, 3), 255, np.uint8))

        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        return Completed()

    monkeypatch.setattr(sd_server, "available", lambda: False)
    monkeypatch.setattr(sd_server, "generate", lambda *a, **k: pytest.fail("server must not run"))
    monkeypatch.setattr(sd_cpp, "ensure_sd_cli", lambda: tmp_path / "sd-cli.exe")
    monkeypatch.setattr(sd_cpp, "ensure_files", lambda files: [file.local_path() for file in files])
    monkeypatch.setattr(sd_cpp.subprocess, "run", fake_run)
    source = np.full((64, 64, 3), 220, np.uint8)
    mask = np.zeros((64, 64), np.uint8)
    mask[8:24, 8:24] = 255
    sd_cpp.SdCppModel("flux3").run(source, mask, {"prompt": "keep"})
    assert "<lora:" in commands[0][commands[0].index("--prompt") + 1]


def test_rorem_never_uses_the_resident_server(monkeypatch):
    monkeypatch.setattr(sd_server, "available", lambda: True)
    assert sd_cpp.SdCppModel("rorem")._resident() is False
