"""Keep the suite away from the real model runtime and the operator's config.json.

FLUX.2/FLUX.3 normally run through a shared resident ``sd-server`` process. Tests
must opt in (``monkeypatch.setattr(sd_server, "available", lambda: True)``) so the
suite never starts that server, downloads weights or runs real inference.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import config
from app.inpaint import sd_server


@pytest.fixture(autouse=True)
def _no_resident_server(monkeypatch):
    monkeypatch.setattr(sd_server, "available", lambda: False)
    monkeypatch.setattr(sd_server, "_session", None)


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
