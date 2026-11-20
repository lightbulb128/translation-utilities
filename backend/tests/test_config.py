from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, llm, main, patch_api
from app.inpaint import config as inpaint_config
from app.vision import config as vision_config


def test_missing_and_empty_config_use_defaults(config_file, configure):
    assert not config_file.exists()
    defaults = config.load_config()
    assert defaults.server.port == 8030 and defaults.server.devPort == 5173
    assert defaults.llm.profiles == {} and llm.available_models() == []
    assert main.llm_status() == {"configured": False, "models": [], "defaultModelId": None}
    configure({})
    assert config.load_config() == defaults
    assert config.model_dir() == config_file.parent / ".models"


def test_example_config_is_valid():
    example = config.ROOT / "config.example.json"
    assert config.AppConfig.model_validate_json(example.read_text()) == config.AppConfig()


@pytest.mark.parametrize("value, field", [
    ([], "root"),
    ({"version": 2}, "version"),
    ({"version": True}, "version"),
    ({"unknown": True}, "unknown"),
    ({"server": {"port": True}}, "server.port"),
    ({"server": {"port": 0}}, "server.port"),
    ({"server": {"devPort": 65536}}, "server.devPort"),
    ({"localModels": {"directory": ""}}, "localModels.directory"),
    ({"localModels": {"device": "gpu"}}, "localModels.device"),
    ({"vision": {"detectionMaxSide": 511}}, "vision.detectionMaxSide"),
    ({"llm": {"image": {"maxSide": "1920"}}}, "llm.image.maxSide"),
    ({"llm": {"image": {"quality": 96}}}, "llm.image.quality"),
    ({"llm": {"defaultProfile": "missing"}}, "defaultProfile"),
    ({"inpaint": {"sdCli": ""}}, "inpaint.sdCli"),
])
def test_invalid_config_reports_fields_without_silent_defaults(configure, value, field):
    configure(value)
    with pytest.raises(config.ConfigError, match=field):
        config.load_config()


@pytest.mark.parametrize("content", [b"{", b"\xff"])
def test_bad_json_and_encoding_are_explicit(config_file, content):
    config_file.write_bytes(content)
    with pytest.raises(config.ConfigError, match="UTF-8 JSON"):
        config.load_config()


def test_bom_is_supported(config_file):
    config_file.write_text('{"server":{"port":8031}}', encoding="utf-8-sig")
    assert config.load_config().server.port == 8031


def test_relative_paths_are_config_relative_and_shared(configure, config_file, monkeypatch, tmp_path):
    configure({"localModels": {"directory": "weights"}, "inpaint": {"sdCli": r"bin\sd-cli.exe"}})
    executable = config_file.parent / "bin" / "sd-cli.exe"
    executable.parent.mkdir()
    executable.touch()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setenv("VISION_MODEL_DIR", str(elsewhere))
    monkeypatch.setenv("INPAINT_SD_CLI", str(elsewhere / "missing.exe"))
    assert config.model_dir() == config_file.parent / "weights"
    assert vision_config.model_dir() == inpaint_config.model_dir() == config.model_dir()
    assert inpaint_config.sd_cli_path() == executable


def test_cpu_preference_is_shared_without_importing_torch(configure, monkeypatch):
    configure({"localModels": {"device": "cpu"}, "vision": {"detectionMaxSide": 2048}})
    monkeypatch.setitem(sys.modules, "torch", None)
    assert vision_config.device() == inpaint_config.device() == "cpu"
    assert vision_config.detect_max_side() == 2048


def test_profiles_default_overrides_reload_and_secret_redaction(configure):
    profile = {"model": "test", "endpoint": "https://private.example/v1", "api_key": "private-key"}
    configure({"llm": {
        "defaultProfile": "second",
        "image": {"maxSide": 1600, "quality": 75},
        "profiles": {"first": profile, "second": {**profile, "image": {"quality": 70}}},
    }})
    selected = llm.load_config()
    assert selected.model_id == "second"
    assert selected.image == llm.ImageInputConfig(1600, 70)
    status = main.llm_status()
    assert status["defaultModelId"] == "second"
    assert "private-key" not in repr(config.load_config())
    assert "private.example" not in repr(config.load_config())
    assert "private-key" not in repr(status) and "private.example" not in repr(status)
    configure({"llm": {"profiles": {"first": profile}}})
    assert llm.load_config().model_id == "first"


def test_validation_never_exposes_secret_values(configure):
    configure({"llm": {"profiles": {"bad": {
        "model": "test", "endpoint": "https://private.example", "api_key": {"token": "private-key"},
    }}}})
    with pytest.raises(config.ConfigError) as error:
        config.load_config()
    assert "api_key" in str(error.value)
    assert "private-key" not in str(error.value) and "private.example" not in str(error.value)


def test_invalid_config_is_visible_in_status_and_blocks_startup(configure):
    configure({"server": {"port": -1}})
    client = TestClient(main.app)
    for route in ("/api/llm/status", "/api/vision/status"):
        response = client.get(route)
        assert response.status_code == 503
        assert "server.port" in response.json()["detail"]
    for app in (main.app, patch_api.app):
        with pytest.raises(config.ConfigError, match="server.port"), TestClient(app):
            pass


def test_main_and_sidecar_share_configured_port_and_allow_explicit_override(configure, monkeypatch):
    configure({"server": {"port": 9012}})
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(patch_api, "TRACE_PATH", config.CONFIG_PATH.parent / "trace.log")
    main.run()
    patch_api.run()
    patch_api.run(port=9013)
    assert [call["port"] for call in calls] == [9012, 9012, 9013]
    assert all(call["host"] == "127.0.0.1" for call in calls)


def test_main_backend_and_standalone_sidecar_expose_the_same_patch_api(monkeypatch):
    monkeypatch.setattr(patch_api.inpaint, "model_options", lambda: [])
    clients = [TestClient(main.app), TestClient(patch_api.app)]
    health = [client.get("/api/patch/health").json() for client in clients]
    assert health[0] == health[1]
    assert health[0]["engine"] == "local-inpaint" and health[0]["protocolVersion"] == 4
    request = {
        "box": {"x": 400, "y": 300, "w": 300, "h": 500},
        "pageWidth": 1200, "pageHeight": 2000,
    }
    plans = [client.post("/api/patch/plan", json=request) for client in clients]
    assert all(plan.status_code == 200 for plan in plans)
    assert plans[0].json() == plans[1].json()


def test_server_cli_outputs_only_public_defaults():
    result = subprocess.run(
        [sys.executable, "-m", "app.config", "--server"],
        cwd=config.ROOT / "backend", capture_output=True, text=True, check=True,
    )
    assert set(json.loads(result.stdout)) == {"port", "devPort"}
