from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main, organize
from app.workspace import Workspace


@pytest.mark.skipif(not main.DIST.is_dir(), reason="frontend build is absent")
def test_unknown_api_route_returns_json_404(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_restore_workspace", lambda: None)
    monkeypatch.setitem(main._state, "workspace", None)
    response = TestClient(main.app).get("/api/organize/not-a-route")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert "unknown API route" in response.json()["detail"]


def test_split_and_merge_plan_routes_accept_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = organize.original_dir(tmp_path)
    make_image(original / "01.png", (255, 255, 255))
    make_image(original / "01c.png", (128, 128, 128))
    make_image(original / "02.png", (255, 255, 255))
    organize.make_transparent(tmp_path)
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    client = TestClient(main.app)

    assert client.get("/api/organize/split").status_code == 200
    split = client.get("/api/organize/split", params={"source": "transparency"})
    assert split.status_code == 200, split.text
    assert split.json()["inputKind"] == "transparency"

    merge = client.get(
        "/api/organize/merge",
        params={"target": 2, "outputFormat": "png", "source": "transparency"},
    )
    assert merge.status_code == 200, merge.text
    body = merge.json()
    assert body["inputKind"] == "transparency"
    assert body["outputFormat"] == "png"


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


def test_transparency_writes_png_with_alpha_for_white_target(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    arr = np.full((40, 40), 255, np.uint8)
    arr[10:20, 10:20] = 0
    Image.fromarray(arr, "L").save(original / "01.png")
    Image.fromarray(arr, "L").save(original / "02.jpg", quality=100)

    result = organize.make_transparent(root, tolerance=10, target="white")

    assert result["files"] == ["01.png", "02.png"]
    assert result["target"] == "white"
    assert result["transparentPixels"] > 0
    output = organize.transparency_dir(root)
    with Image.open(output / "01.png") as image:
        assert image.mode == "LA"
        rgba = image.convert("RGBA")
        assert rgba.getpixel((0, 0)) == (255, 255, 255, 0)
        assert rgba.getpixel((15, 15)) == (0, 0, 0, 255)
    with Image.open(output / "02.png") as image:
        rgba = image.convert("RGBA")
        assert rgba.getpixel((0, 0))[3] == 0
        assert rgba.getpixel((15, 15))[3] == 255


def test_transparency_tolerance_and_black_target(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    arr = np.full((30, 30), 0, np.uint8)
    arr[5:10, 5:10] = 200
    arr[20, 20] = 3
    Image.fromarray(arr, "L").save(original / "01.png")

    organize.make_transparent(root, tolerance=5, target="black")
    output = organize.transparency_dir(root) / "01.png"
    with Image.open(output) as image:
        rgba = image.convert("RGBA")
        assert rgba.getpixel((0, 0)) == (0, 0, 0, 0)
        assert rgba.getpixel((7, 7)) == (200, 200, 200, 255)
        assert rgba.getpixel((20, 20))[3] == 0

    organize.make_transparent(root, tolerance=2, target="black", overwrite=True)
    with Image.open(output) as image:
        rgba = image.convert("RGBA")
        assert rgba.getpixel((20, 20))[3] == 255


def test_transparency_requires_confirmation_and_reports_collisions(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    make_image(original / "01.png", (255, 255, 255))

    organize.make_transparent(root)
    with pytest.raises(FileExistsError):
        organize.make_transparent(root)

    make_image(original / "01.jpg", (255, 255, 255))
    with pytest.raises(ValueError, match="both map to 01.png"):
        organize.make_transparent(root, overwrite=True)


def test_phases_accept_an_explicit_input_folder(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_image(original / "01.png", (255, 255, 255))
    make_image(original / "01c.png", (128, 128, 128))
    make_image(original / "02.png", (255, 255, 255))
    organize.make_transparent(root)

    compressed = organize.compress(root, max_kb=0, source="transparency")
    assert compressed["inputKind"] == "transparency"
    assert organize.list_images(organize.compressed_dir(root))

    plan = organize.split_plan(root, "transparency")
    assert plan["inputKind"] == "transparency"
    assert plan["inputDir"] == str(organize.transparency_dir(root))
    organize.split(root, source="transparency")
    assert organize.list_images(organize.censored_dir(root))

    merge = organize.merge_plan(root, 2, "jpg", "transparency")
    assert merge["inputKind"] == "transparency"
    assert merge["total"] == 2

    with pytest.raises(ValueError, match="input folder must be one of"):
        organize.split_plan(root, "censored")


def test_run_all_runs_transparency_before_compressing(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    for name in ["01", "02", "03"]:
        make_image(original / f"{name}.png", (255, 255, 255))

    result = organize.run_all(
        root,
        gray_names=[],
        transparency=True,
        max_kb=0,
        target=2,
        overwrite=True,
    )

    assert len(result["transparency"]["files"]) == 3
    assert result["compress"]["inputKind"] == "transparency"
    assert "transparent" in result["message"]
    assert (organize.merged_dir(root) / "02-03.jpg").is_file()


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


def test_compress_png_preserves_alpha_and_applies_pixel_area_scale(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_image(original / "01.png", (12, 34, 56, 128), mode="RGBA", size=(100, 80))

    result = organize.compress(
        root,
        quality=100,
        max_kb=0,
        output_format="png",
        downscale_factor=0.5,
    )

    assert result["files"] == ["01.png"]
    assert result["outputFormat"] == "png"
    assert result["downscaleFactor"] == 0.5
    with Image.open(organize.compressed_dir(root) / "01.png") as image:
        assert image.mode == "RGBA"
        assert image.size == (71, 57)
        assert image.getpixel((0, 0))[3] == 128


def test_compress_jpeg_always_applies_downscale_factor(tmp_path: Path) -> None:
    root = tmp_path
    make_image(organize.original_dir(root) / "01.png", (12, 34, 56), size=(100, 80))

    organize.compress(root, max_kb=0, downscale_factor=0.5)

    with Image.open(organize.compressed_dir(root) / "01.jpg") as image:
        assert image.size == (71, 57)


def test_run_all_passes_format_and_scale_to_compression(tmp_path: Path) -> None:
    make_image(
        organize.original_dir(tmp_path) / "01.png",
        (12, 34, 56, 128),
        mode="RGBA",
        size=(100, 80),
    )

    result = organize.run_all(
        tmp_path,
        gray_names=[],
        quality=100,
        max_kb=0,
        downscale_factor=0.5,
        output_format="png",
        overwrite=True,
    )

    assert result["compress"]["files"] == ["01.png"]
    with Image.open(organize.compressed_dir(tmp_path) / "01.png") as image:
        assert image.mode == "RGBA"
        assert image.size == (71, 57)


def test_compress_keeps_grayscale_output(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    Image.fromarray(np.full((40, 40), 128, np.uint8), "L").save(original / "01.png")

    organize.compress(root, max_kb=0)
    with Image.open(organize.compressed_dir(root) / "01.jpg") as image:
        assert image.mode == "L"

    organize.compress(root, max_kb=0, output_format="png", overwrite=True)
    with Image.open(organize.compressed_dir(root) / "01.png") as image:
        assert image.mode == "L"


def test_compress_keeps_grayscale_alpha_and_flattens_to_gray(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True)
    alpha = np.full((40, 40), 255, np.uint8)
    alpha[:, :20] = 0
    la = np.dstack([np.full((40, 40), 200, np.uint8), alpha])
    Image.fromarray(la, "LA").save(original / "01.png")

    organize.compress(root, quality=100, max_kb=0, output_format="png")
    with Image.open(organize.compressed_dir(root) / "01.png") as image:
        assert image.mode == "LA"
        assert image.getchannel("A").getextrema() == (0, 255)

    organize.compress(root, quality=20, max_kb=0, output_format="png", overwrite=True)
    with Image.open(organize.compressed_dir(root) / "01.png") as image:
        assert image.mode == "LA"
        assert image.getchannel("A").getextrema() == (0, 255)

    organize.compress(root, max_kb=0, overwrite=True)
    with Image.open(organize.compressed_dir(root) / "01.jpg") as image:
        assert image.mode == "L"
        assert image.getpixel((0, 0)) == 255


def test_merge_keeps_grayscale_output(tmp_path: Path) -> None:
    original = organize.original_dir(tmp_path)
    original.mkdir(parents=True)
    for name in ("01", "02", "03"):
        Image.fromarray(np.full((30, 30), 100, np.uint8), "L").save(
            original / f"{name}.png"
        )
    merged = organize.merged_dir(tmp_path)

    organize.merge(tmp_path, 2, max_kb=0, overwrite=True)
    with Image.open(merged / "02-03.jpg") as image:
        assert image.mode == "L"

    organize.merge(
        tmp_path, 2, max_kb=0, overwrite=True, output_format="png"
    )
    with Image.open(merged / "02-03.png") as image:
        assert image.mode == "L"


def test_png_quality_uses_a_smooth_level_ramp() -> None:
    assert organize.png_levels(100) is None
    assert organize.png_levels(95) == 201
    assert organize.png_levels(50) == 23
    assert organize.png_levels(20) == 5
    levels = [organize.png_levels(quality) for quality in range(1, 100)]
    assert levels == sorted(levels)
    # 95 stays far from the 256-colour palette it used to collapse to.
    assert organize.png_levels(95) ** 3 > 1_000_000
    assert organize.png_colours(95) == organize.png_levels(95) ** 3


def test_png_quality_quantises_opaque_pages(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(2).integers(0, 256, (120, 120, 3), dtype=np.uint8)
    Image.fromarray(noise).save(original / "01.png")

    full = organize.compress(root, quality=100, max_kb=0, output_format="png")
    full_size = (organize.compressed_dir(root) / "01.png").stat().st_size
    near = organize.compress(
        root, quality=95, max_kb=0, output_format="png", overwrite=True
    )
    near_output = organize.compressed_dir(root) / "01.png"
    near_size = near_output.stat().st_size
    with Image.open(near_output) as image:
        assert image.mode == "RGB"
    reduced = organize.compress(
        root, quality=20, max_kb=0, output_format="png", overwrite=True
    )

    output = organize.compressed_dir(root) / "01.png"
    assert full["files"] == near["files"] == reduced["files"] == ["01.png"]
    assert near_size <= full_size
    with Image.open(output) as image:
        assert image.mode == "P"
    assert output.stat().st_size < near_size


def test_png_quality_keeps_alpha_exact_when_colours_shrink(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(4).integers(0, 256, (120, 120, 3), dtype=np.uint8)
    alpha = np.full((120, 120, 1), 255, dtype=np.uint8)
    alpha[:, :60] = 0
    Image.fromarray(np.concatenate([noise, alpha], axis=2), "RGBA").save(
        original / "01.png"
    )

    result = organize.compress(root, quality=60, max_kb=0, output_format="png")

    assert result["files"] == ["01.png"]
    with Image.open(organize.compressed_dir(root) / "01.png") as image:
        assert image.mode == "RGBA"
        assert image.crop((0, 0, 60, 120)).getchannel("A").getextrema() == (0, 0)
        assert image.crop((60, 0, 120, 120)).getchannel("A").getextrema() == (255, 255)


def test_png_ignores_the_size_cap_and_never_degrades_quality(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(6).integers(0, 256, (200, 200, 3), dtype=np.uint8)
    Image.fromarray(noise).save(original / "01.png")

    uncapped = organize.compress(root, quality=100, max_kb=0, output_format="png")
    baseline = (organize.compressed_dir(root) / "01.png").read_bytes()
    capped = organize.compress(
        root, quality=100, max_kb=1, output_format="png", overwrite=True
    )

    assert uncapped["files"] == capped["files"] == ["01.png"]
    assert capped["warnings"] == []
    assert (organize.compressed_dir(root) / "01.png").read_bytes() == baseline


def test_png_full_quality_stays_lossless(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    original.mkdir(parents=True, exist_ok=True)
    noise = np.random.default_rng(8).integers(0, 256, (120, 120, 3), dtype=np.uint8)
    source = Image.fromarray(noise)
    source.save(original / "01.png")

    organize.compress(root, quality=100, max_kb=0, output_format="png")

    with Image.open(organize.compressed_dir(root) / "01.png") as image:
        assert image.mode == "RGB"
        assert np.array_equal(np.array(image), np.array(source))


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


def test_merge_png_preserves_alpha_for_fixed_and_batched_outputs(tmp_path: Path) -> None:
    original = organize.original_dir(tmp_path)
    make_image(original / "01.png", (10, 20, 30, 64), mode="RGBA")
    make_image(original / "01a.png", (10, 20, 30))
    make_image(original / "02-03.png", (10, 20, 30))
    make_image(original / "04.png", (40, 50, 60, 96), mode="RGBA")
    make_image(original / "05.png", (70, 80, 90))
    make_image(original / "06.png", (100, 110, 120))

    plan = organize.merge_plan(tmp_path, 4, output_format="png")
    assert plan["outputFormat"] == "png"
    assert plan["outputs"] == [
        "01.png",
        "01a.png",
        "02-03.png",
        "04-06.png",
    ]

    result = organize.merge(
        tmp_path, 4, quality=100, max_kb=0, overwrite=True, output_format="png"
    )
    merged = organize.merged_dir(tmp_path)
    assert result["outputFormat"] == "png"
    with Image.open(merged / "01.png") as image:
        assert image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 64
    with Image.open(merged / "01a.png") as image:
        assert image.mode == "RGB"
    with Image.open(merged / "04-06.png") as image:
        assert image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 96
        assert image.getpixel((0, 32))[3] == 255


def test_merge_png_quality_controls_palette_output(tmp_path: Path) -> None:
    original = organize.original_dir(tmp_path)
    original.mkdir(parents=True)
    rng = np.random.default_rng(9)
    for name in ("01", "02", "03"):
        Image.fromarray(rng.integers(0, 256, (60, 60, 3), dtype=np.uint8)).save(
            original / f"{name}.png"
        )

    result = organize.merge(
        tmp_path, 2, quality=20, max_kb=0, overwrite=True, output_format="png"
    )

    assert result["outputs"] == ["01.png", "02-03.png"]
    with Image.open(organize.merged_dir(tmp_path) / "02-03.png") as image:
        assert image.mode == "P"


def make_la(path: Path, size: tuple[int, int] = (40, 60), value: int = 180) -> None:
    width, height = size
    alpha = np.full((height, width), 255, np.uint8)
    alpha[:, : width // 2] = 0
    la = np.dstack([np.full((height, width), value, np.uint8), alpha])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(la, "LA").save(path)


def test_merge_keeps_a_transparent_grayscale_batch_in_la(tmp_path: Path) -> None:
    original = organize.original_dir(tmp_path)
    for name in ("02", "03", "04"):
        make_la(original / f"{name}.png")
    single = (original / "02.png").stat().st_size

    result = organize.merge(
        tmp_path, 2, quality=100, max_kb=0, overwrite=True, output_format="png"
    )

    merged = organize.merged_dir(tmp_path)
    assert result["outputs"] == ["02.png", "03-04.png"]
    # A single-page batch must not be widened to RGBA.
    with Image.open(merged / "02.png") as image:
        assert image.mode == "LA"
        assert image.getchannel("A").getextrema() == (0, 255)
    assert (merged / "02.png").stat().st_size <= single
    with Image.open(merged / "03-04.png") as image:
        assert image.mode == "LA"
        assert image.size == (40, 120)


def test_merge_widens_only_when_colour_is_present(tmp_path: Path) -> None:
    root = tmp_path
    original = organize.original_dir(root)
    make_la(original / "02.png", (30, 40), 90)
    alpha = np.full((40, 30), 255, np.uint8)
    alpha[:, :15] = 0
    Image.fromarray(
        np.dstack([
            np.full((40, 30), 90, np.uint8),
            np.full((40, 30), 20, np.uint8),
            np.full((40, 30), 200, np.uint8),
            alpha,
        ]),
        "RGBA",
    ).save(original / "03.png")

    organize.merge(root, 1, quality=100, max_kb=0, overwrite=True, output_format="png")

    merged = organize.merged_dir(root)
    with Image.open(merged / "02-03.png") as image:
        assert image.mode == "RGBA"
        assert image.getpixel((20, 45))[2] == 200


def test_merge_png_ignores_the_size_cap(tmp_path: Path) -> None:
    original = organize.original_dir(tmp_path)
    original.mkdir(parents=True)
    rng = np.random.default_rng(12)
    for name in ("01", "02", "03"):
        Image.fromarray(rng.integers(0, 256, (40, 40, 3), dtype=np.uint8)).save(
            original / f"{name}.png"
        )
    merged = organize.merged_dir(tmp_path)

    organize.merge(tmp_path, 2, max_kb=0, overwrite=True, output_format="png")
    baseline = (merged / "02-03.png").read_bytes()
    result = organize.merge(
        tmp_path, 2, max_kb=1, overwrite=True, output_format="png"
    )

    assert result["warnings"] == []
    assert (merged / "02-03.png").read_bytes() == baseline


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
        merge_output_format="png",
        overwrite=True,
    )
    assert result["gray"]["converted"] == ["01.png"]
    assert len(result["compress"]["files"]) == 9
    assert result["split"]["skipped"]
    assert len(result["merge"]["outputs"]) == 5
    assert all(name.endswith(".png") for name in result["merge"]["outputs"])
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
