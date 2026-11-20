from pathlib import Path

import pytest

from app import embed3_api
from app.embed3 import fonts


def write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_global_cache_paths_are_under_state() -> None:
    assert fonts.CACHE_ROOT == fonts.ROOT / ".state" / "cache" / "embed-v3"
    assert fonts.registry.cache_dir == fonts.CACHE_ROOT / "fonts"
    assert embed3_api.CACHE_ROOT == fonts.CACHE_ROOT


def test_no_legacy_cache_creates_nothing(tmp_path: Path) -> None:
    fonts.migrate_legacy_cache(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_migration_preserves_state_models_and_workspace_caches(tmp_path: Path) -> None:
    legacy = tmp_path / ".cache" / "embed-v3"
    write(legacy / "fonts" / "faces" / "face.ttf", "font")
    write(legacy / "samples" / "sample.png", "sample")
    untouched = [
        write(legacy / "text" / "render.png", "render"),
        write(tmp_path / ".cache" / "preview" / "01.jpg", "preview"),
        write(tmp_path / ".state" / "workspace.json", "state"),
        write(tmp_path / ".state" / "upload" / "test.json", "credentials"),
        write(tmp_path / ".models" / "weights.bin", "weights"),
    ]
    before = {path: path.read_bytes() for path in untouched}

    fonts.migrate_legacy_cache(tmp_path)
    fonts.migrate_legacy_cache(tmp_path)

    destination = tmp_path / ".state" / "cache" / "embed-v3"
    assert (destination / "fonts" / "faces" / "face.ttf").read_text() == "font"
    assert (destination / "samples" / "sample.png").read_text() == "sample"
    assert not (legacy / "fonts").exists()
    assert not (legacy / "samples").exists()
    assert {path: path.read_bytes() for path in untouched} == before


def test_migration_merges_disjoint_directories_and_removes_empty_legacy_root(tmp_path: Path) -> None:
    legacy = tmp_path / ".cache" / "embed-v3"
    destination = tmp_path / ".state" / "cache" / "embed-v3"
    write(legacy / "fonts" / "faces" / "old.ttf", "old")
    write(destination / "fonts" / "faces" / "new.ttf", "new")

    fonts.migrate_legacy_cache(tmp_path)

    assert (destination / "fonts" / "faces" / "old.ttf").read_text() == "old"
    assert (destination / "fonts" / "faces" / "new.ttf").read_text() == "new"
    assert not (tmp_path / ".cache").exists()


@pytest.mark.parametrize("directory_conflict", [False, True])
def test_conflicts_fail_before_moving_any_files(tmp_path: Path, directory_conflict: bool) -> None:
    legacy = tmp_path / ".cache" / "embed-v3"
    destination = tmp_path / ".state" / "cache" / "embed-v3"
    movable = write(legacy / "fonts" / "face.ttf", "font")
    source = write(legacy / "samples" / "sample.png", "old")
    target = destination / "samples" / "sample.png"
    if directory_conflict:
        target.mkdir(parents=True)
    else:
        write(target, "new")

    with pytest.raises(FileExistsError, match="Cannot migrate repository cache"):
        fonts.migrate_legacy_cache(tmp_path)

    assert movable.read_text() == "font"
    assert source.read_text() == "old"
    if directory_conflict:
        assert target.is_dir()
    else:
        assert target.read_text() == "new"
