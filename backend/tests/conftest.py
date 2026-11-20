from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import config


@pytest.fixture(autouse=True)
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    return path


@pytest.fixture
def configure(config_file: Path):
    def write(value: dict) -> Path:
        config_file.write_text(json.dumps(value), encoding="utf-8")
        return config_file

    return write
