from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main, organize


@pytest.mark.skipif(not main.DIST.is_dir(), reason="frontend build is absent")
def test_unknown_api_route_returns_json_404(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_restore_workspace", lambda: None)
    monkeypatch.setitem(main._state, "workspace", None)
    response = TestClient(main.app).get("/api/organize/not-a-route")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert "unknown API route" in response.json()["detail"]


def make_image(path: Path, color, mode: str = "RGB", size: tuple[int, int] = (24, 32)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, color).save(path)


def merge_fixture(root: Path) -> None:
    original = organize.original_dir(root)
    for name in ["01", "01a", "02", "03", "04", "05-06", "07", "08", "09"]:
        tone = (128, 128, 128) if name == "01" else (20, 40, 60)
        make_image(original / f"{name}.png", tone)


def test_grayscale_scan_and_apply_overwrites_in_place(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_image(original / "01.png", (128, 128, 128))
    make_image(original / "02.png", (255, 0, 0))

    scan = organize.scan_gray(root)
    assert scan["total"] == 2
    assert [item["name"] for item in scan["candidates"]] == ["01.png"]
    assert scan["candidates"][0]["mode"] == "RGB"
    assert scan["candidates"][0]["grayRatio"] == 1.0

    result = organize.apply_gray(root, ["01.png", "02.png"])
    assert result["converted"] == ["01.png"]
    assert [item["name"] for item in result["skipped"]] == ["02.png"]
    assert "no longer effectively grayscale" in result["skipped"][0]["reason"]

    with Image.open(original / "01.png") as image:
        assert image.mode == "L"
    with Image.open(original / "02.png") as image:
        assert image.mode == "RGB"


def test_gray_ratio_threshold_is_configurable(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    arr = np.full((30, 30, 3), 128, dtype=np.uint8)
    arr[:3] = (255, 0, 0)
    Image.fromarray(arr).save(original / "01.png")

    assert organize.scan_gray(root, ratio=0.90, sample=1)["candidates"]
    assert organize.scan_gray(root, ratio=0.95, sample=1)["candidates"] == []


def test_gray_scan_is_repeatable(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    arr = np.full((64, 64, 3), 128, dtype=np.uint8)
    arr[:8] = (255, 0, 0)
    Image.fromarray(arr).save(original / "01.png")

    first = organize.scan_gray(root, ratio=0.90, sample=3)
    second = organize.scan_gray(root, ratio=0.90, sample=3)
    assert first == second


def test_gray_scan_can_sample_pixels(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    arr = np.full((30, 30, 3), 128, dtype=np.uint8)
    arr[:, 1] = (255, 0, 0)
    Image.fromarray(arr).save(original / "01.png")

    assert organize.scan_gray(root, ratio=0.98, sample=1)["candidates"] == []
    sampled = organize.scan_gray(root, ratio=0.98, sample=5)
    assert [item["name"] for item in sampled["candidates"]] == ["01.png"]
    assert sampled["sample"] == 5
    assert sampled["ratio"] == 0.98
    assert sampled["threshold"] == 10

    result = organize.apply_gray(root, ["01.png"], ratio=0.98, sample=5)
    assert result["converted"] == ["01.png"]
    with Image.open(original / "01.png") as image:
        assert image.mode == "L"


def test_compress_writes_jpegs_and_reports_collisions(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_image(original / "01.png", (128, 128, 128))
    make_image(original / "02.png", (255, 0, 0, 128), mode="RGBA")

    result = organize.compress(root, quality=80, max_kb=0)
    compressed = organize.compressed_dir(root)
    assert result["files"] == ["01.jpg", "02.jpg"]
    assert (compressed / "01.jpg").is_file()
    assert (compressed / "02.jpg").is_file()
    with Image.open(compressed / "02.jpg") as image:
        assert image.mode == "RGB"

    with pytest.raises(FileExistsError):
        organize.compress(root, quality=80, max_kb=0)
    organize.compress(root, quality=80, max_kb=0, overwrite=True)

    make_image(original / "03.png", (0, 0, 0))
    make_image(original / "03.jpg", (255, 255, 255))
    with pytest.raises(ValueError, match="both map to 03.jpg"):
        organize.compress(root, quality=80, max_kb=0, overwrite=True)


def test_compress_reports_a_size_cap_warning(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(1).integers(0, 256, (160, 160, 3), dtype=np.uint8)
    Image.fromarray(noise).save(original / "01.png")

    result = organize.compress(root, quality=95, max_kb=1)
    assert result["files"] == ["01.jpg"]
    assert result["warnings"]
    assert "still" in result["warnings"][0]


def test_split_pairs_any_extension_and_prefers_compressed(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_image(original / "18.png", (10, 10, 10))
    make_image(original / "18c.png", (200, 200, 200))
    make_image(original / "19.png", (0, 0, 0))
    make_image(original / "20.jpg", (0, 0, 0))
    make_image(original / "21.png", (0, 0, 0))
    make_image(original / "21c.jpg", (90, 90, 90))

    organize.compressed_dir(root).mkdir(parents=True)
    plan = organize.split_plan(root)
    assert plan["inputKind"] == "original"
    assert plan["total"] == 4
    pairs = {pair["base"]: pair for pair in plan["pairs"]}
    assert pairs["18"]["output"] == "18.png"
    assert pairs["21"]["output"] == "21.jpg"
    assert plan["canRun"]

    result = organize.split(root)
    assert not result["skipped"]
    assert result["copied"] == 4
    censored = organize.censored_dir(root)
    assert (censored / "18.png").is_file()
    assert not (censored / "18c.png").exists()
    assert (censored / "21.jpg").is_file()
    with Image.open(censored / "18.png") as image:
        assert image.getpixel((0, 0)) == (200, 200, 200)

    compressed = organize.compressed_dir(root)
    make_image(compressed / "01.png", (0, 0, 0))
    make_image(compressed / "02.png", (0, 0, 0))
    assert organize.split_plan(root)["inputKind"] == "compressed"


def test_split_without_pairs_does_nothing(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_image(original / "01.png", (0, 0, 0))
    make_image(original / "02.png", (0, 0, 0))

    plan = organize.split_plan(root)
    assert plan["pairs"] == []
    assert not plan["canRun"]
    assert "No <number>/<number>c pairs" in plan["reason"]

    result = organize.split(root)
    assert result["skipped"]
    assert not organize.censored_dir(root).exists()


def test_merge_keeps_title_and_spreads_and_hits_the_target(tmp_path: Path) -> None:
    root = tmp_path
    merge_fixture(root)

    plan = organize.merge_plan(root, 5)
    assert plan["feasible"]
    assert plan["total"] == 9
    assert plan["fixedCount"] == 3
    assert plan["batchCount"] == 2
    assert plan["outputCount"] == 5
    assert {item["source"] for item in plan["fixed"]} == {"01.png", "01a.png", "05-06.png"}
    assert [
        batch["output"] for run in plan["runs"] for batch in run["batches"]
    ] == ["02-04.jpg", "07-09.jpg"]

    result = organize.merge(root, 5, quality=90, overwrite=True)
    merged = organize.merged_dir(root)
    assert set(result["outputs"]) == {
        "01.jpg",
        "01a.jpg",
        "05-06.jpg",
        "02-04.jpg",
        "07-09.jpg",
    }
    for name in result["outputs"]:
        assert (merged / name).is_file()
    with Image.open(merged / "02-04.jpg") as image:
        assert image.size == (24, 96)


def test_merge_puts_extra_pages_in_later_batches(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    for name in ["01", "02", "03", "04", "05", "06", "07", "08", "09"]:
        make_image(original / f"{name}.png", (0, 0, 0))

    plan = organize.merge_plan(root, 4)
    assert plan["feasible"]
    assert [
        batch["output"] for run in plan["runs"] for batch in run["batches"]
    ] == ["02-03.jpg", "04-06.jpg", "07-09.jpg"]


def test_merge_size_cap_defaults_to_ten_megabytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path
    merge_fixture(root)
    calls: list[int] = []
    original = organize._save_jpeg_capped

    def record(image, target, quality, max_kb, dpi):
        calls.append(max_kb)
        return original(image, target, quality, max_kb, dpi)

    monkeypatch.setattr(organize, "_save_jpeg_capped", record)
    organize.merge(root, 5, quality=90, overwrite=True)
    assert calls
    assert all(value == organize.DEFAULT_MERGE_MAX_KB for value in calls)

    calls.clear()
    organize.merge(root, 5, quality=90, max_kb=0, overwrite=True)
    assert calls
    assert all(value == 0 for value in calls)


def test_merge_reports_a_size_cap_warning(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    noise = np.random.default_rng(1).integers(0, 256, (160, 160, 3), dtype=np.uint8)
    for name in ["01", "02", "03"]:
        Image.fromarray(noise).save(original / f"{name}.png")

    result = organize.merge(root, 2, quality=95, max_kb=1, overwrite=True)
    assert result["maxKb"] == 1
    assert result["warnings"]
    assert "still" in result["warnings"][0]


def test_merge_refuses_when_no_merge_is_needed_or_it_cannot_fit(tmp_path: Path) -> None:
    root = tmp_path
    merge_fixture(root)

    no_merge = organize.merge_plan(root, 9)
    assert not no_merge["feasible"]
    assert "No merge needed" in no_merge["reason"]

    too_small = organize.merge_plan(root, 4)
    assert not too_small["feasible"]
    assert "Cannot fit" in too_small["reason"]
    assert len(too_small["runs"]) == 2
    assert too_small["singleCount"] == 6

    with pytest.raises(ValueError, match="Cannot fit"):
        organize.merge(root, 1, overwrite=True)


def test_merge_keeps_18_18_as_a_spread(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    for name in ["01", "02", "03", "18-18", "20", "21"]:
        make_image(original / f"{name}.png", (0, 0, 0))

    plan = organize.merge_plan(root, 4)
    assert plan["feasible"]
    assert "18-18.jpg" in [item["output"] for item in plan["fixed"]]
    assert plan["outputCount"] == 4


def test_merge_reports_overlapping_numbered_files(tmp_path: Path) -> None:
    root = tmp_path / "dup-title"
    original = organize.original_dir(root)
    for name in ["01", "001", "02", "03"]:
        make_image(original / f"{name}.png", (0, 0, 0))
    plan = organize.merge_plan(root, 3)
    assert not plan["feasible"]
    assert any("001.png overlaps 01.png" in item for item in plan["problems"])

    root = tmp_path / "dup-spread"
    original = organize.original_dir(root)
    for name in ["01", "02", "18", "18-18"]:
        make_image(original / f"{name}.png", (0, 0, 0))
    plan = organize.merge_plan(root, 2)
    assert not plan["feasible"]
    assert any("18.png overlaps 18-18.png" in item for item in plan["problems"])


def test_merge_ignores_a_stale_censored_folder_without_pairs(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    compressed = organize.compressed_dir(root)
    make_image(original / "01.png", (0, 0, 0))
    make_image(original / "02.png", (0, 0, 0))
    make_image(compressed / "01.png", (0, 0, 0))
    make_image(compressed / "02.png", (0, 0, 0))
    make_image(organize.censored_dir(root) / "99.png", (255, 255, 255))

    assert organize.merge_plan(root, 2)["inputKind"] == "compressed"

    make_image(compressed / "02c.png", (200, 200, 200))
    assert organize.merge_plan(root, 2)["inputKind"] == "compressed"

    censored = organize.censored_dir(root)
    (censored / "99.png").unlink()
    make_image(censored / "01.png", (0, 0, 0))
    make_image(censored / "02.png", (0, 0, 0))
    assert organize.merge_plan(root, 2)["inputKind"] == "censored"


def test_merge_ignores_a_mismatched_censored_folder(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    compressed = organize.compressed_dir(root)
    for name in ["01", "02", "02c", "03"]:
        make_image(original / f"{name}.png", (0, 0, 0))
        make_image(compressed / f"{name}.png", (0, 0, 0))
    censored = organize.censored_dir(root)
    make_image(censored / "01.png", (0, 0, 0))
    make_image(censored / "02.png", (0, 0, 0))

    assert organize.merge_plan(root, 3)["inputKind"] == "compressed"

    make_image(censored / "03.png", (0, 0, 0))
    assert organize.merge_plan(root, 3)["inputKind"] == "censored"


def test_merge_ignores_a_censored_folder_older_than_its_sources(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    compressed = organize.compressed_dir(root)
    for name in ["01", "02", "02c"]:
        make_image(original / f"{name}.png", (0, 0, 0))
        make_image(compressed / f"{name}.png", (0, 0, 0))

    organize.split(root)
    assert organize.merge_plan(root, 2)["inputKind"] == "censored"

    future = time.time() + 10
    os.utime(compressed / "01.png", (future, future))
    assert organize.merge_plan(root, 2)["inputKind"] == "compressed"

    organize.split(root, overwrite=True)
    assert organize.merge_plan(root, 2)["inputKind"] == "censored"


def test_merge_input_priority(tmp_path: Path) -> None:
    root = tmp_path
    make_image(organize.original_dir(root) / "01.png", (0, 0, 0))
    make_image(organize.original_dir(root) / "02.png", (0, 0, 0))
    make_image(organize.compressed_dir(root) / "01.png", (0, 0, 0))
    make_image(organize.compressed_dir(root) / "02.png", (0, 0, 0))
    assert organize.merge_plan(root, 2)["inputKind"] == "compressed"

    make_image(organize.compressed_dir(root) / "02c.png", (200, 200, 200))
    make_image(organize.censored_dir(root) / "01.png", (0, 0, 0))
    make_image(organize.censored_dir(root) / "02.png", (0, 0, 0))
    assert organize.merge_plan(root, 2)["inputKind"] == "censored"


def test_run_all_clears_a_stale_censored_folder_without_pairs(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    for name in ["01", "02", "03"]:
        make_image(original / f"{name}.png", (0, 0, 0))
    make_image(organize.censored_dir(root) / "99.png", (255, 255, 255))

    result = organize.run_all(
        root, gray_names=[], quality=90, max_kb=0, target=2, overwrite=True
    )
    assert result["split"]["skipped"]
    assert result["split"].get("cleared") is True
    assert organize.list_images(organize.censored_dir(root)) == []
    assert result["merge"]["inputKind"] == "compressed"


def test_run_all_runs_every_step_and_reports_a_skipped_merge(tmp_path: Path) -> None:
    root = tmp_path
    merge_fixture(root)

    result = organize.run_all(
        root,
        gray_names=["01.png"],
        quality=90,
        max_kb=0,
        target=5,
        overwrite=True,
    )
    assert result["gray"]["converted"] == ["01.png"]
    assert len(result["compress"]["files"]) == 9
    assert result["split"]["skipped"]
    assert len(result["merge"]["outputs"]) == 5
    with Image.open(organize.original_dir(root) / "01.png") as image:
        assert image.mode == "L"

    impossible = organize.run_all(
        root,
        gray_names=[],
        quality=90,
        max_kb=0,
        target=1,
        overwrite=True,
    )
    assert impossible["merge"]["skipped"]
    assert "Cannot fit" in impossible["merge"]["reason"]
    assert "merge skipped" in impossible["message"]
