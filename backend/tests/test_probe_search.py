from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app import probe_search


def _write_config(path: Path, profiles: dict) -> None:
    path.write_text(json.dumps({"llm": {"profiles": profiles}}), encoding="utf-8")


def test_probe_reports_sources_and_rejects_unknown_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    config_path = tmp_path / "config.json"
    _write_config(config_path, {"searching": {**base, "webSearch": {"tool": {"type": "web_search"}}}})
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["tools"] == [{"type": "web_search"}]
        return httpx.Response(
            200,
            json={
                "output_text": "Steins;Gate was written by 5pb. and Nitroplus.",
                "usage": {"input_tokens": 9, "output_tokens": 4},
                "output": [
                    {
                        "type": "web_search_call",
                        "action": {"sources": [{"url": "https://example.com/sg"}]},
                    }
                ],
            },
        )

    original_client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler),
            **{k: v for k, v in kwargs.items() if k != "transport"},
        ),
    )

    assert probe_search.main(["--model", "searching"]) == 0
    out = capsys.readouterr().out
    assert "searching" in out
    assert "searched" in out
    assert "sources=1" in out
    assert "https://example.com/sg" in out

    with pytest.raises(SystemExit) as unknown:
        probe_search.main(["--model", "missing"])
    assert unknown.value.code == 2


def test_probe_reports_endpoint_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    config_path = tmp_path / "config.json"
    _write_config(config_path, {"broken": base})
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    original_client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler),
            **{k: v for k, v in kwargs.items() if k != "transport"},
        ),
    )

    assert probe_search.main(["--model", "broken"]) == 1


def test_probe_without_profiles_is_an_argument_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    _write_config(config_path, {})
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)

    with pytest.raises(SystemExit) as empty:
        probe_search.main([])
    assert empty.value.code == 2
