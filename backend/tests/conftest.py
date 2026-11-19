"""Keep the suite away from the real model runtime.

FLUX.2/FLUX.3 normally run through a shared resident ``sd-server`` process. Tests
must opt in (``monkeypatch.setattr(sd_server, "available", lambda: True)``) so the
suite never starts that server, downloads weights or runs real inference.
"""

from __future__ import annotations

import pytest

from app.inpaint import sd_server


@pytest.fixture(autouse=True)
def _no_resident_server(monkeypatch):
    monkeypatch.setattr(sd_server, "available", lambda: False)
    monkeypatch.setattr(sd_server, "_session", None)
