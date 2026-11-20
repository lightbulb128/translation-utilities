from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.inpaint import download as inpaint_download
from app.vision import download, layout, ocr

INPAINT_FILES = (
    inpaint_download.LAMA,
    inpaint_download.AOT,
    *inpaint_download.ROREM_FILES,
    *inpaint_download.FLUX2_FILES,
    *inpaint_download.FLUX3_FILES,
)


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    from app.config import CONFIG_PATH

    CONFIG_PATH.write_text(json.dumps({"localModels": {"directory": str(tmp_path / "models")}}), encoding="utf-8")
    calls: list[dict] = []

    def hf_hub_download(**kwargs) -> str:
        calls.append(kwargs)
        path = Path(kwargs["local_dir"]) / kwargs["filename"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return str(path)

    def snapshot_download(**kwargs) -> str:
        calls.append(kwargs)
        if kwargs["repo_id"] == ocr.BABERU_REPO:
            for name in ocr.BABERU_FILES:
                path = Path(kwargs["local_dir"]) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
        return str(tmp_path)

    fake = SimpleNamespace(
        hf_hub_download=hf_hub_download,
        snapshot_download=snapshot_download,
        calls=calls,
        runtime_calls=[],
    )

    def ensure_sd_cli() -> Path:
        path = (
            tmp_path / "models" / "inpaint" / "sd-cpp"
            / inpaint_download.SD_CLI_VERSION / "sd-cli.exe"
        )
        fake.runtime_calls.append(path)
        return path

    monkeypatch.setattr(inpaint_download, "ensure_sd_cli", ensure_sd_cli)
    monkeypatch.setattr(inpaint_download, "ensure_pup_runtime", lambda: tmp_path / "llama-server.exe")
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    return fake


def test_prefetch_uses_inference_paths_and_required_files(
    hub: SimpleNamespace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    download.download_models()

    root = tmp_path / "models"
    assert hub.calls == [
        {
            "repo_id": layout.REPO_ID,
            "filename": layout.WEIGHT_FILE,
            "local_dir": str(root / layout.REPO_ID),
        },
        {
            "repo_id": ocr.BABERU_REPO,
            "local_dir": str(root / ocr.BABERU_REPO),
            "allow_patterns": list(ocr.BABERU_FILES),
        },
        {
            "repo_id": ocr.MANGA_REPO,
            "cache_dir": str(root / "hf"),
            "allow_patterns": ["*.json", "*.txt", "*.safetensors", "*.model"],
        },
    ] + [
        {
            "repo_id": file.repo,
            "filename": file.filename,
            "local_dir": str(root / "inpaint" / file.repo.replace("/", "--")),
        }
        for file in INPAINT_FILES
    ]
    assert layout.installed()
    assert all((ocr.BaberuRecognizer().root / name).is_file() for name in ocr.BABERU_FILES)
    assert "All local model downloads complete." in capsys.readouterr().out


def test_prefetch_includes_all_inpainting_assets(
    hub: SimpleNamespace, tmp_path: Path
) -> None:
    download.download_models()

    assert all(file.local_path().is_file() for file in INPAINT_FILES)
    assert hub.runtime_calls == [
        tmp_path / "models" / "inpaint" / "sd-cpp"
        / inpaint_download.SD_CLI_VERSION / "sd-cli.exe"
    ]


def test_cached_local_files_are_reused(hub: SimpleNamespace) -> None:
    download.download_models()
    hub.calls.clear()
    download.download_models()
    assert [call["repo_id"] for call in hub.calls] == [ocr.MANGA_REPO]


def test_prefetch_uses_unified_config_independently_of_environment(
    hub: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app.config import CONFIG_PATH

    configured = tmp_path / "configured"
    monkeypatch.setenv("VISION_MODEL_DIR", str(tmp_path / "obsolete"))
    download.download_models()
    assert hub.calls[0]["local_dir"] == str(tmp_path / "models" / layout.REPO_ID)

    CONFIG_PATH.write_text(json.dumps({"localModels": {"directory": str(configured)}}), encoding="utf-8")
    hub.calls.clear()
    download.download_models()
    assert hub.calls[0]["local_dir"] == str(configured / layout.REPO_ID)
    assert all(
        file.local_path() == configured / "inpaint" / file.repo.replace("/", "--") / file.filename
        and file.local_path().is_file()
        for file in INPAINT_FILES
    )


def test_missing_hub_has_install_instructions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    with pytest.raises(SystemExit, match="requirements-vision.txt"):
        download.download_models()


def test_failed_download_does_not_report_success(
    hub: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(**kwargs) -> str:
        raise OSError("network unavailable")

    monkeypatch.setattr(hub, "snapshot_download", fail)
    with pytest.raises(RuntimeError, match="network unavailable"):
        download.download_models()
    assert "All local model downloads complete." not in capsys.readouterr().out


@pytest.mark.parametrize("stage", ["weights", "runtime"])
def test_failed_inpaint_download_does_not_report_success(
    stage: str,
    hub: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*args) -> Path:
        raise RuntimeError(f"inpainting {stage} download failed")

    monkeypatch.setattr(
        inpaint_download, "ensure_file" if stage == "weights" else "ensure_sd_cli", fail
    )
    with pytest.raises(RuntimeError, match=f"inpainting {stage} download failed"):
        download.download_models()
    assert "All local model downloads complete." not in capsys.readouterr().out
