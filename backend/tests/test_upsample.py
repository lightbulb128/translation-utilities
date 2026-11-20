from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from PIL import Image

from app.inpaint import download, sd_cpp, upsample


def answer(text="Expanded edit caption", finish="stop"):
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}]}


@pytest.mark.parametrize("body", [
    {}, {"choices": []}, answer(""), answer("cut short", "length"),
    answer("<think>reasoning"), answer(None), {"choices": [None]},
])
def test_invalid_or_truncated_captions_fail(body):
    with pytest.raises(RuntimeError, match="upsampler"):
        upsample._caption(body)


def test_reference_is_rgb_jpeg_with_official_size_budget():
    image = np.zeros((2200, 1700, 3), dtype=np.uint8)
    encoded = upsample._reference(image)
    reference = Image.open(io.BytesIO(base64.b64decode(encoded.split(",", 1)[1])))
    assert reference.format == "JPEG" and reference.mode == "RGB"
    assert reference.width % 32 == reference.height % 32 == 0
    assert reference.width * reference.height <= 1024 * 1024


@pytest.fixture
def runtime(monkeypatch, tmp_path):
    prompts = tmp_path / "system_prompts.json"
    prompts.write_text(json.dumps({"i2i": "Official editing system prompt"}), encoding="utf-8")
    monkeypatch.setattr(upsample, "ensure_pup_runtime", lambda: tmp_path / "llama-server.exe")
    monkeypatch.setattr(upsample, "ensure_files", lambda _: [tmp_path / "model", tmp_path / "projector", prompts])
    state = SimpleNamespace(terminated=False, waited=False, command=None, payload=None,
                            body=answer(), health=[200], exit_code=None, error=None,
                            wait_timeout=False, killed=False, gets=0)

    class Process:
        def __init__(self, command, **kwargs):
            state.command = command
            self.returncode = state.exit_code

        def poll(self):
            return state.exit_code

        def terminate(self):
            state.terminated = True

        def wait(self, timeout=None):
            state.waited = True
            if state.wait_timeout:
                state.wait_timeout = False
                raise subprocess.TimeoutExpired("llama-server", 10)

        def kill(self):
            state.killed = True

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["base_url"].startswith("http://127.0.0.1:")
            assert kwargs["headers"]["Authorization"].startswith("Bearer ")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *args, **kwargs):
            state.gets += 1
            value = state.health.pop(0) if len(state.health) > 1 else state.health[0]
            if isinstance(value, Exception):
                raise value
            return httpx.Response(value)

        def post(self, url, *, json, timeout):
            assert url == "/v1/chat/completions" and timeout > 0
            state.payload = json
            if state.error:
                raise state.error
            return httpx.Response(200, json=state.body, request=httpx.Request("POST", "http://localhost"))

    monkeypatch.setattr(upsample.subprocess, "Popen", Process)
    monkeypatch.setattr(httpx, "Client", Client)
    return state


def test_edit_upsampling_sends_reference_and_official_settings_then_unloads(runtime):
    result = upsample.upsample(np.zeros((64, 64, 3), dtype=np.uint8), "Remove letters")
    assert result == "Expanded edit caption"
    payload = runtime.payload
    assert payload["messages"][0]["content"] == "Official editing system prompt"
    content = payload["messages"][1]["content"]
    assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "User request: Remove letters" in content[1]["text"]
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload["temperature"] == payload["presence_penalty"] == 0
    assert payload["max_tokens"] == 3584
    assert "--mmproj" in runtime.command and "--no-webui" in runtime.command
    assert runtime.command[runtime.command.index("--host") + 1] == "127.0.0.1"
    assert runtime.terminated and runtime.waited


def test_waits_until_ready_and_force_stops_a_stuck_process(runtime):
    runtime.health = [httpx.ConnectError("starting"), 503, 200]
    runtime.wait_timeout = True
    assert upsample.upsample(np.zeros((64, 64, 3), dtype=np.uint8), "edit") == "Expanded edit caption"
    assert runtime.gets == 3 and runtime.killed


def test_real_local_http_process_is_ready_authenticated_and_reaped(monkeypatch, tmp_path):
    prompts = tmp_path / "system_prompts.json"
    prompts.write_text('{"i2i":"Edit the reference image"}', encoding="utf-8")
    monkeypatch.setattr(upsample, "ensure_pup_runtime", lambda: tmp_path / "llama-server.exe")
    monkeypatch.setattr(upsample, "ensure_files", lambda _: [tmp_path / "model", tmp_path / "projector", prompts])
    real_popen = subprocess.Popen
    processes = []
    script = """
import http.server, json, sys
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def do_POST(self):
        assert self.headers["Authorization"] == "Bearer " + sys.argv[2]
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        response = json.dumps({"choices":[{"message":{"content":"Local caption"},"finish_reason":"stop"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""

    def launch(command, **kwargs):
        process = real_popen([
            sys.executable, "-c", script,
            command[command.index("--port") + 1], command[command.index("--api-key") + 1],
        ], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(upsample.subprocess, "Popen", launch)
    assert upsample.upsample(np.zeros((64, 64, 3), dtype=np.uint8), "edit", timeout=15) == "Local caption"
    assert len(processes) == 1 and processes[0].poll() is not None


@pytest.mark.parametrize("failure", ["empty", "truncated", "http", "startup", "timeout"])
def test_upsampling_failure_always_cleans_up(runtime, failure):
    if failure == "empty":
        runtime.body = answer("")
    elif failure == "truncated":
        runtime.body = answer("partial", "length")
    elif failure == "http":
        runtime.error = httpx.ReadTimeout("inference timed out")
    elif failure == "startup":
        runtime.exit_code = 1
    with pytest.raises(RuntimeError, match="upsampler"):
        upsample.upsample(
            np.zeros((64, 64, 3), dtype=np.uint8), "Remove letters",
            timeout=0 if failure == "timeout" else 10,
        )
    assert runtime.waited
    assert runtime.terminated or failure == "startup"


def test_flux3_never_generates_after_upsampling_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(sd_cpp, "ensure_sd_cli", lambda: tmp_path / "sd-cli.exe")
    monkeypatch.setattr(sd_cpp, "ensure_files", lambda _: [tmp_path / name for name in ("model", "vae", "encoder", "lora")])

    def fail(*args):
        raise RuntimeError("no memory")

    monkeypatch.setattr(upsample, "upsample", fail)
    monkeypatch.setattr(sd_cpp.subprocess, "run", lambda *args, **kwargs: pytest.fail("must not generate"))
    with pytest.raises(sd_cpp.InpaintRuntimeError, match="upsampling failed: no memory"):
        sd_cpp.SdCppModel("flux3").run(
            np.zeros((64, 64, 3), dtype=np.uint8), np.ones((64, 64), dtype=np.uint8) * 255,
            {"upsamplePrompt": True},
        )


def test_asset_download_errors_are_explicit(monkeypatch):
    def fail():
        raise httpx.ConnectError("download unavailable")

    monkeypatch.setattr(upsample, "ensure_pup_runtime", fail)
    with pytest.raises(RuntimeError, match="assets could not be loaded: download unavailable"):
        upsample.upsample(np.zeros((64, 64, 3), dtype=np.uint8), "edit")


def test_runtime_download_checks_hash_and_reuses_install(monkeypatch, tmp_path):
    import zipfile

    monkeypatch.setattr("app.inpaint.config.model_dir", lambda: tmp_path)
    calls = []

    def fetch(url, target):
        calls.append(url)
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("llama-server.exe", b"exe")
            archive.writestr("ggml-vulkan.dll", b"dll")

    monkeypatch.setattr(download, "_download", fetch)
    monkeypatch.setattr(download, "_sha256", lambda _: download.PUP_RUNTIME_SHA256)
    installed = download.ensure_pup_runtime()
    assert installed.read_bytes() == b"exe"
    assert installed.with_name("ggml-vulkan.dll").read_bytes() == b"dll"
    assert download.ensure_pup_runtime() == installed
    assert len(calls) == 1


def test_runtime_checksum_failure_is_not_published(monkeypatch, tmp_path):
    monkeypatch.setattr("app.inpaint.config.model_dir", lambda: tmp_path)
    monkeypatch.setattr(download, "_download", lambda url, path: path.write_bytes(b"bad"))
    with pytest.raises(RuntimeError, match="checksum"):
        download.ensure_pup_runtime()
    assert download.config.pup_cli_path() is None


def test_prefetch_upsampler_failure_is_not_success(monkeypatch):
    monkeypatch.setattr(download, "ensure_sd_cli", lambda: Path("sd-cli.exe"))
    monkeypatch.setattr(download, "ensure_files", lambda files: [])

    def fail():
        raise RuntimeError("upsampler download failed")

    monkeypatch.setattr(download, "ensure_pup_runtime", fail)
    with pytest.raises(RuntimeError, match="upsampler download failed"):
        download.download(("flux3",), upsample_prompt=True)


def test_prefetch_does_not_download_optional_upsampler_by_default(monkeypatch):
    calls = []
    monkeypatch.setattr(download, "ensure_sd_cli", lambda: Path("sd-cli.exe"))
    monkeypatch.setattr(download, "ensure_files", lambda files: calls.extend(files) or [])
    monkeypatch.setattr(download, "ensure_pup_runtime", lambda: pytest.fail("upsampler is optional"))
    download.download(("flux3",))
    assert calls == list(download.FLUX3_FILES)


def test_review_cache_stamps_include_upsampler_assets_and_runtime(monkeypatch, tmp_path):
    from app.embed3.review import _model_stamp

    monkeypatch.setattr("app.inpaint.config.model_dir", lambda: tmp_path)
    before = _model_stamp("flux3", True)
    without_upsampling = _model_stamp("flux3")
    flux2 = _model_stamp("flux2")
    file = download.FLUX3_PUP_FILES[0].local_path()
    file.parent.mkdir(parents=True)
    file.write_bytes(b"weights")
    assert _model_stamp("flux3", True) != before
    assert _model_stamp("flux3") == without_upsampling
    before = _model_stamp("flux3", True)
    monkeypatch.setattr(upsample, "UPSAMPLE_VERSION", upsample.UPSAMPLE_VERSION + 1)
    assert _model_stamp("flux3", True) != before
    before = _model_stamp("flux3", True)
    runtime = tmp_path / "runtime.exe"
    runtime.write_bytes(b"runtime")
    monkeypatch.setattr(download.config, "pup_cli_path", lambda: runtime)
    assert _model_stamp("flux3", True) != before
    assert _model_stamp("flux3") == without_upsampling
    assert _model_stamp("flux2") == flux2


def test_flux3_status_does_not_require_optional_upsampler(monkeypatch, tmp_path):
    from app.inpaint import registry

    monkeypatch.setattr("app.inpaint.config.model_dir", lambda: tmp_path)
    monkeypatch.setattr(registry, "_has_modules", lambda *args: True)
    monkeypatch.setattr(registry, "_runtime_detail", lambda: None)
    monkeypatch.setattr(download.config, "sd_cli_path", lambda: tmp_path / "sd-cli.exe")
    for file in download.FLUX3_FILES:
        path = file.local_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    options = {item.id: item for item in registry.model_options()}
    assert options["flux2"].available
    assert options["flux3"].available and options["flux3"].downloaded
