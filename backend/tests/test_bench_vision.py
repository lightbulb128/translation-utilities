from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from app import bench_vision


def test_bench_vision_rejects_missing_image_and_unknown_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    models = tmp_path / "config.json"
    models.write_text(
        json.dumps(
            {"llm": {"profiles": {
                "fast": {
                    "model": "vision-model",
                    "endpoint": "https://models.example/v1",
                    "api_key": "hidden",
                }}}
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.config.CONFIG_PATH", models)
    image = tmp_path / "sample.png"
    Image.new("RGB", (64, 64), "white").save(image)

    with pytest.raises(SystemExit) as missing:
        bench_vision.main([str(tmp_path / "missing.png")])
    assert missing.value.code == 2

    with pytest.raises(SystemExit) as unknown:
        bench_vision.main([str(image), "--models", "does-not-exist"])
    assert unknown.value.code == 2
