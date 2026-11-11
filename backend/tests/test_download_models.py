from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.vision import download, layout, ocr


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    monkeypatch.setenv("VISION_MODEL_DIR", str(tmp_path / "models"))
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
    )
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
    ]
    assert layout.installed()
    assert all((ocr.BaberuRecognizer().root / name).is_file() for name in ocr.BABERU_FILES)
    assert "All local model downloads complete." in capsys.readouterr().out


def test_cached_local_files_are_reused(hub: SimpleNamespace) -> None:
    download.download_models()
    hub.calls.clear()
    download.download_models()
    assert [call["repo_id"] for call in hub.calls] == [ocr.MANGA_REPO]


def test_prefetch_loads_repo_env_without_overriding_environment(
    hub: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(download, "ROOT", tmp_path)
    configured = tmp_path / "configured"
    (tmp_path / ".env").write_text(f"VISION_MODEL_DIR={configured.as_posix()}\n", encoding="utf-8")
    download.download_models()
    assert hub.calls[0]["local_dir"] == str(tmp_path / "models" / layout.REPO_ID)

    monkeypatch.delenv("VISION_MODEL_DIR")
    hub.calls.clear()
    download.download_models()
    assert hub.calls[0]["local_dir"] == str(configured / layout.REPO_ID)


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
