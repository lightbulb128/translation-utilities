from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="PowerShell is not installed")


def test_launcher_help_from_another_directory(tmp_path: Path) -> None:
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-File", str(ROOT / "run.ps1"), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "install" in result.stdout
    assert "build" in result.stdout
    assert "buildrun" in result.stdout
    assert "download_models" in result.stdout
    assert "ps-plugin" in result.stdout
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
        (["install", "--port", "1234"], "does not accept port"),
        (["install", "--api-port", "1234"], "does not accept port"),
        (["build", "--port", "1234"], "does not accept port"),
        (["build", "--api-port", "1234"], "does not accept port"),
        (["buildrun", "--api-port", "1234"], "only supported by dev"),
        (["ps-plugin", "--api-port", "1234"], "only supported by dev"),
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


@pytest.fixture
def installer(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "repo with spaces"
    root.mkdir()
    shutil.copy2(ROOT / "run.ps1", root / "run.ps1")
    (root / "frontend").mkdir()
    python = root / ".venv" / "Scripts" / "python.exe"
    log = tmp_path / "commands.jsonl"
    harness = tmp_path / "install.ps1"
    harness.write_text(
        r"""
$ErrorActionPreference = 'Stop'
function Invoke-FakeCommand {
    param([string]$Name, [object[]]$Arguments)
    if ($Name -eq 'npm') { $stage = 'frontend' }
    elseif ($Arguments[1] -eq 'venv') { $stage = 'venv' }
    elseif ($Arguments[0] -eq '-c') { $stage = 'torch-check' }
    elseif ($Arguments -contains '--index-url') { $stage = 'torch' }
    else { $stage = 'backend' }
    @{stage=$stage; arguments=@($Arguments); cwd="$pwd"} |
        ConvertTo-Json -Compress | Add-Content -LiteralPath $env:INSTALL_TEST_LOG
    if ($stage -eq $env:INSTALL_TEST_FAIL) {
        $global:LASTEXITCODE = 7
        return
    }
    if ($stage -eq 'venv') {
        New-Item -ItemType Directory -Force (Split-Path $env:INSTALL_TEST_PYTHON) | Out-Null
        New-Item -ItemType File -Force $env:INSTALL_TEST_PYTHON | Out-Null
    }
    if ($stage -eq 'torch-check') { Write-Output $env:INSTALL_TEST_TORCH }
    $global:LASTEXITCODE = 0
}
function python { Invoke-FakeCommand 'python' $args }
function npm { Invoke-FakeCommand 'npm' $args }
Set-Item -LiteralPath "Function:\$env:INSTALL_TEST_PYTHON" -Value {
    Invoke-FakeCommand 'python' $args
}
function nvidia-smi {
    if ($env:INSTALL_TEST_GPU -eq 'failed') { $global:LASTEXITCODE = 1; return }
    Write-Output $env:INSTALL_TEST_GPU
    $global:LASTEXITCODE = 0
}
function Get-Command {
    param([string]$Name, [string]$ErrorAction)
    if ($Name -eq $env:INSTALL_TEST_MISSING) { return }
    if ($Name -eq 'nvidia-smi' -and $env:INSTALL_TEST_GPU -eq 'absent') { return }
    Microsoft.PowerShell.Core\Get-Command -Name $Name -ErrorAction SilentlyContinue
}
& $env:INSTALL_TEST_LAUNCHER install
""",
        encoding="utf-8",
    )

    def run(
        gpu: str = "absent",
        existing: bool = False,
        fail: str = "",
        missing: str = "",
        torch: str = "",
    ) -> tuple[subprocess.CompletedProcess[str], list[dict]]:
        if existing:
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-File", str(harness)],
            cwd=tmp_path,
            env={
                **os.environ,
                "INSTALL_TEST_LOG": str(log),
                "INSTALL_TEST_PYTHON": str(python),
                "INSTALL_TEST_LAUNCHER": str(root / "run.ps1"),
                "INSTALL_TEST_GPU": gpu,
                "INSTALL_TEST_FAIL": fail,
                "INSTALL_TEST_MISSING": missing,
                "INSTALL_TEST_TORCH": torch,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return result, calls

    return SimpleNamespace(run=run, root=root, python=python)


@pytest.mark.parametrize(
    ("gpu", "variant", "warning"),
    [
        ("absent", "cpu", ""),
        ("CUDA Version: 12.8", "cu128", ""),
        ("CUDA Version: 13.0", "cu128", ""),
        ("CUDA Version: 12.7", "cpu", "below 12.8"),
        ("CUDA Version: N/A", "cpu", "Could not determine"),
        ("failed", "cpu", "nvidia-smi failed"),
    ],
)
def test_install_selects_torch_and_installs_all_dependencies(
    installer: SimpleNamespace, gpu: str, variant: str, warning: str
) -> None:
    result, calls = installer.run(gpu=gpu)
    assert result.returncode == 0, result.stderr
    assert [call["stage"] for call in calls] == [
        "venv", "torch-check", "torch", "backend", "frontend"
    ]
    assert calls[0]["arguments"] == ["-m", "venv", str(installer.root / ".venv")]
    assert calls[2]["arguments"] == [
        "-m", "pip", "install", "--upgrade", "--index-url",
        f"https://download.pytorch.org/whl/{variant}", "torch>=2.10", "torchvision",
    ]
    assert calls[3]["arguments"] == [
        "-m", "pip", "install", "-r", str(installer.root / "backend" / "requirements.txt"),
        "-r", str(installer.root / "backend" / "requirements-vision.txt"),
    ]
    assert calls[4]["arguments"] == ["ci", "--include=dev"]
    assert calls[4]["cwd"] == str(installer.root / "frontend")
    assert "All dependencies installed." in result.stdout
    if warning:
        assert warning in result.stdout


@pytest.mark.parametrize(
    ("torch", "reinstall"),
    [("", False), ("2.10.0+cpu", False), ("2.10.0+cu128", True)],
)
def test_install_reuses_venv_and_corrects_torch_build(
    installer: SimpleNamespace, torch: str, reinstall: bool
) -> None:
    result, calls = installer.run(existing=True, torch=torch)
    assert result.returncode == 0, result.stderr
    assert [call["stage"] for call in calls] == ["torch-check", "torch", "backend", "frontend"]
    assert ("--force-reinstall" in calls[1]["arguments"]) == reinstall


@pytest.mark.parametrize("stage", ["venv", "torch-check", "torch", "backend", "frontend"])
def test_install_stops_on_failure(installer: SimpleNamespace, stage: str) -> None:
    result, calls = installer.run(fail=stage)
    assert result.returncode != 0
    assert "failed (exit 7)" in result.stderr
    assert calls[-1]["stage"] == stage
    assert "All dependencies installed." not in result.stdout


@pytest.mark.parametrize("missing", ["python", "npm"])
def test_install_reports_missing_tools(installer: SimpleNamespace, missing: str) -> None:
    result, calls = installer.run(missing=missing)
    assert result.returncode != 0
    assert f"{'Python' if missing == 'python' else 'npm'} is missing" in result.stderr
    assert calls == []


@pytest.fixture
def builder(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "repo with spaces"
    root.mkdir()
    shutil.copy2(ROOT / "run.ps1", root / "run.ps1")
    frontend = root / "frontend"
    frontend.mkdir()
    log = tmp_path / "commands.jsonl"
    harness = tmp_path / "build.ps1"
    harness.write_text(
        r"""
$ErrorActionPreference = 'Stop'
function npm {
    @{arguments=@($args); cwd="$pwd"} |
        ConvertTo-Json -Compress | Add-Content -LiteralPath $env:BUILD_TEST_LOG
    if ($args[0] -eq $env:BUILD_TEST_FAIL) { $global:LASTEXITCODE = 9; return }
    $global:LASTEXITCODE = 0
}
function Get-Command {
    param([string]$Name, [string]$ErrorAction)
    if ($Name -eq 'npm') { return [pscustomobject]@{ Name = 'npm' } }
    Microsoft.PowerShell.Core\Get-Command -Name $Name -ErrorAction SilentlyContinue
}
& $env:BUILD_TEST_LAUNCHER build
""",
        encoding="utf-8",
    )

    def run(with_dependencies: bool = False, fail: str = "") -> tuple[subprocess.CompletedProcess[str], list[dict]]:
        if with_dependencies:
            (frontend / "node_modules").mkdir()
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-File", str(harness)],
            cwd=tmp_path,
            env={
                **os.environ,
                "BUILD_TEST_LOG": str(log),
                "BUILD_TEST_LAUNCHER": str(root / "run.ps1"),
                "BUILD_TEST_FAIL": fail,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return result, calls

    return SimpleNamespace(run=run, root=root, frontend=frontend)


def test_build_uses_installed_dependencies(builder: SimpleNamespace) -> None:
    result, calls = builder.run(with_dependencies=True)
    assert result.returncode == 0, result.stderr
    assert [call["arguments"] for call in calls] == [["run", "build"]]
    assert calls[0]["cwd"] == str(builder.frontend)
    assert "Frontend build ready" in result.stdout


def test_build_installs_missing_dependencies(builder: SimpleNamespace) -> None:
    result, calls = builder.run()
    assert result.returncode == 0, result.stderr
    assert [call["arguments"] for call in calls] == [["ci"], ["run", "build"]]
    assert {call["cwd"] for call in calls} == {str(builder.frontend)}


@pytest.mark.parametrize("fail", ["ci", "run"])
def test_build_stops_on_failure(builder: SimpleNamespace, fail: str) -> None:
    result, calls = builder.run(fail=fail)
    assert result.returncode != 0
    assert "failed (exit 9)" in result.stderr
    assert "Frontend build ready" not in result.stdout
    assert calls[-1]["arguments"][0] == fail


@pytest.fixture
def configured_launcher(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "configured repo"
    app = root / "backend" / "app"
    app.mkdir(parents=True)
    shutil.copy2(ROOT / "backend" / "app" / "config.py", app / "config.py")
    (app / "__init__.py").touch()
    shutil.copy2(ROOT / "run.ps1", root / "run.ps1")
    plugin = root / "ps-plugin"
    plugin.mkdir()
    for name in ("start-server.ps1", "install.ps1", "manifest.json", "main.js", "index.html", "styles.css"):
        shutil.copy2(ROOT / "ps-plugin" / name, plugin / name)
    for name in ("lib", "icons"):
        shutil.copytree(ROOT / "ps-plugin" / name, plugin / name)
    frontend = root / "frontend"
    (frontend / "dist").mkdir(parents=True)
    (frontend / "dist" / "index.html").touch()
    (frontend / "node_modules").mkdir()
    python = root / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    log = tmp_path / "configured-commands.jsonl"
    harness = tmp_path / "configured-launcher.ps1"
    harness.write_text(
        r"""
$ErrorActionPreference = 'Stop'
function Record-Call([string]$Name, [object[]]$Arguments) {
    @{name=$Name; arguments=@($Arguments); target=$env:VITE_API_TARGET} |
        ConvertTo-Json -Compress | Add-Content -LiteralPath $env:CONFIG_TEST_LOG
}
Set-Item -LiteralPath "Function:\$env:CONFIG_TEST_PYTHON" -Value {
    if ($args[1] -eq 'app.config') {
        & $env:CONFIG_TEST_REAL_PYTHON @args
        $global:LASTEXITCODE = $LASTEXITCODE
    }
    else { Record-Call 'python' $args; $global:LASTEXITCODE = 0 }
}
function npm {
    Record-Call 'npm' $args
    if ($env:CONFIG_TEST_FAIL -eq 'build') { $global:LASTEXITCODE = 9; return }
    $global:LASTEXITCODE = 0
}
function Get-Command {
    param([string]$Name, [string]$ErrorAction)
    if ($Name -eq 'npm') { return [pscustomobject]@{ Name = 'npm' } }
    Microsoft.PowerShell.Core\Get-Command -Name $Name -ErrorAction SilentlyContinue
}
function Start-Process {
    param($FilePath, $ArgumentList, $WorkingDirectory, [switch]$PassThru, [switch]$NoNewWindow)
    Record-Call 'start' $ArgumentList
    throw 'Development launch captured'
}
function Invoke-RestMethod {
    if ($env:CONFIG_TEST_REUSE -eq '1') {
        return @{engine='local-inpaint'; protocolVersion=4}
    }
    throw 'No existing server'
}
$arguments = @()
foreach ($argument in ($env:CONFIG_TEST_ARGUMENTS | ConvertFrom-Json)) { $arguments += [string]$argument }
& $env:CONFIG_TEST_SCRIPT @arguments
""",
        encoding="utf-8",
    )

    def run(script="run.ps1", arguments=("run",), data=None, reuse=False, fail=""):
        if data is not None:
            (root / "config.json").write_text(json.dumps(data), encoding="utf-8")
        log.unlink(missing_ok=True)
        result = subprocess.run(
            [POWERSHELL, "-NoProfile", "-File", str(harness)],
            cwd=tmp_path, env={
                **os.environ,
                "APPDATA": str(tmp_path / "appdata"),
                "CONFIG_TEST_LOG": str(log),
                "CONFIG_TEST_PYTHON": str(python),
                "CONFIG_TEST_REAL_PYTHON": sys.executable,
                "CONFIG_TEST_SCRIPT": str(root / script),
                "CONFIG_TEST_ARGUMENTS": json.dumps(arguments),
                "CONFIG_TEST_REUSE": "1" if reuse else "0",
                "CONFIG_TEST_FAIL": fail,
            },
            capture_output=True, text=True, check=False, timeout=60,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return result, calls

    return SimpleNamespace(run=run, root=root, appdata=tmp_path / "appdata")


@pytest.mark.parametrize("override, expected", [((), 9012), (("--port", "9013"), 9013)])
def test_run_uses_configured_port_and_cli_override(configured_launcher, override, expected):
    result, calls = configured_launcher.run(
        arguments=("run", *override), data={"server": {"port": 9012}},
    )
    assert result.returncode == 0, result.stderr
    assert calls[-1]["arguments"][-2:] == ["--port", expected]


@pytest.mark.parametrize("override, expected", [((), 9012), (("--port", "9013"), 9013)])
def test_buildrun_rebuilds_then_serves_with_configured_port(configured_launcher, override, expected):
    result, calls = configured_launcher.run(
        arguments=("buildrun", *override), data={"server": {"port": 9012}},
    )
    assert result.returncode == 0, result.stderr
    assert calls[0]["name"] == "npm"
    assert calls[0]["arguments"] == ["run", "build"]
    assert calls[-1]["name"] == "python"
    assert calls[-1]["arguments"][:2] == ["-m", "uvicorn"]
    assert calls[-1]["arguments"][-2:] == ["--port", expected]
    assert "Frontend build ready" in result.stdout
    assert f"Serving http://127.0.0.1:{expected}" in result.stdout


def test_buildrun_stops_before_serving_when_the_build_fails(configured_launcher):
    result, calls = configured_launcher.run(
        arguments=("buildrun",),
        data={"server": {"port": 9012}},
        fail="build",
    )
    assert result.returncode != 0
    assert "Frontend build failed (exit 9)" in result.stderr
    assert [call["name"] for call in calls] == ["npm"]
    assert "Serving http" not in result.stdout


def test_launcher_rejects_bad_config_before_starting_any_process(configured_launcher):
    result, calls = configured_launcher.run(data={"server": {"port": "secret-invalid-value"}})
    assert result.returncode != 0 and not calls
    assert "server.port" in result.stderr
    assert "secret-invalid-value" not in result.stderr


def test_sidecar_uses_same_port_or_reuses_running_main_backend(configured_launcher):
    for reuse in (False, True):
        result, calls = configured_launcher.run(
            script=r"ps-plugin\start-server.ps1", arguments=(),
            data={"server": {"port": 9012}}, reuse=reuse,
        )
        assert result.returncode == 0, result.stderr
        if reuse:
            assert calls == []
            assert "already running" in result.stdout
        else:
            assert calls[-1]["arguments"] == ["-m", "app.patch_api", "--port", 9012]


@pytest.mark.parametrize("override, expected", [((), 9012), (("--port", "9013"), 9013)])
def test_ps_plugin_command_starts_sidecar_with_configured_port(configured_launcher, override, expected):
    for reuse in (False, True):
        result, calls = configured_launcher.run(
            arguments=("ps-plugin", *override), data={"server": {"port": 9012}}, reuse=reuse,
        )
        assert result.returncode == 0, result.stderr
        if reuse:
            assert calls == []
            assert "already running" in result.stdout
        else:
            assert calls[-1]["arguments"] == ["-m", "app.patch_api", "--port", expected]


def test_plugin_installer_copies_only_public_config_and_adds_custom_port_permissions(configured_launcher):
    result, _ = configured_launcher.run(
        script=r"ps-plugin\install.ps1", arguments=(), data={
            "server": {"port": 9123},
            "llm": {"profiles": {"private": {
                "model": "test", "endpoint": "https://private.example", "api_key": "do-not-copy",
            }}},
        },
    )
    assert result.returncode == 0, result.stderr
    installed = configured_launcher.appdata / "Adobe" / "UXP" / "Plugins" / "External" / "com.local.translation-utilities.comfypatch"
    # UXP rejects a manifest that starts with a UTF-8 BOM ("Manifest has invalid
    # JSON"), which is exactly what Windows PowerShell's -Encoding UTF8 produces,
    # so both generated files must be written BOM-free.
    assert (installed / "manifest.json").read_bytes().startswith(b"{")
    for name in ("manifest.json", "lib/connection.js"):
        assert not (installed / name).read_bytes().startswith(b"\xef\xbb\xbf"), name
    connection = (installed / "lib" / "connection.js").read_text(encoding="utf-8")
    assert "http://127.0.0.1:9123" in connection
    assert "do-not-copy" not in connection and "private.example" not in connection
    manifest = json.loads((installed / "manifest.json").read_text(encoding="utf-8"))
    assert "http://127.0.0.1:9123" in manifest["requiredPermissions"]["network"]["domains"]
    assert not (installed / "config.json").exists()


def test_development_passes_shared_api_port_to_backend(configured_launcher):
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        api_port = sock.getsockname()[1]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        ui_port = sock.getsockname()[1]
    result, calls = configured_launcher.run(
        arguments=("dev",), data={"server": {"port": api_port, "devPort": ui_port}},
    )
    assert result.returncode != 0 and "Development launch captured" in result.stderr
    started = next(call for call in calls if call["name"] == "start")
    assert started["arguments"][-3:] == ["--port", str(api_port), "--reload"]


def test_development_checks_configured_ui_port_against_shared_api_port(configured_launcher):
    result, calls = configured_launcher.run(
        arguments=("dev",), data={"server": {"port": 9012, "devPort": 9012}},
    )
    assert result.returncode != 0 and "must be different" in result.stderr
    assert not calls
