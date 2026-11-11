from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not installed")


@pytest.mark.parametrize("script", ["run.ps1", "dev.ps1"])
def test_launcher_help_from_another_directory(script: str, tmp_path: Path) -> None:
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-File", str(ROOT / script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "download_models" in result.stdout
    assert "--api-port" in result.stdout


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["unknown"], "Unknown command"),
        (["run", "--unknown"], "Unknown option"),
        (["run", "--port"], "requires a port"),
        (["run", "--port", "abc"], "requires a port"),
        (["run", "--port", "0"], "requires a port"),
        (["run", "--port", "65536"], "requires a port"),
        (["run", "-Port", "-1"], "requires a port"),
        (["run", "--api-port", "1234"], "only supported by dev"),
        (["download_models", "--port", "1234"], "does not accept port"),
        (["dev", "--port", "1234", "--api-port", "1234"], "must be different"),
    ],
)
def test_invalid_launcher_arguments_fail(arguments: list[str], message: str, tmp_path: Path) -> None:
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-File", str(ROOT / "run.ps1"), *arguments],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert message in result.stderr
