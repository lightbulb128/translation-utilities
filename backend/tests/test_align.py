"""End-to-end checks for generate/export using a throwaway workspace."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from app import align
from app.jobs import Job
from app.models import ExportRequest, GenerateRequest, SizeSpec
from app.workspace import Workspace


def write_page(path: Path, paper: tuple[int, int], offset: tuple[int, int], angle: float) -> None:
    width, height = paper
    canvas = np.full((height + 200, width + 200), 12, np.uint8)
    canvas[100 : 100 + height, 100 : 100 + width] = 230
    cv2.rectangle(canvas, (100, 100), (100 + width - 1, 100 + height - 1), 170, 2)
    matrix = cv2.getRotationMatrix2D(
        (canvas.shape[1] / 2, canvas.shape[0] / 2), angle, 1.0
    )
    rotated = cv2.warpAffine(canvas, matrix, (canvas.shape[1], canvas.shape[0]), borderValue=12)
    padded = np.full((rotated.shape[0] + 40, rotated.shape[1] + 40), 12, np.uint8)
    padded[20:-20, 20:-20] = rotated
    padded = np.roll(padded, offset[1], axis=0)
    padded = np.roll(padded, offset[0], axis=1)
    Image.fromarray(padded, mode="L").save(path, dpi=(600, 600))


@pytest.fixture()
def workspace(tmp_path: Path) -> Workspace:
    scan = tmp_path / "scan"
    scan.mkdir()
    write_page(scan / "01.png", (420, 620), (0, 0), 0.6)
    write_page(scan / "02.png", (420, 620), (14, -8), 0.5)
    write_page(scan / "03.png", (400, 600), (6, 10), -0.4)
    write_page(scan / "04.png", (420, 620), (-10, 4), 0.8)
    write_page(scan / "05.png", (420, 620), (8, 6), -0.9)
    return Workspace(tmp_path)


def test_generate_interior_gives_shared_size(workspace: Workspace) -> None:
    job = Job("test")
    align.generate(
        workspace,
        GenerateRequest(scope="all", sizePolicy="interior"),
        job,
    )
    crops = {page.id: workspace.transform(page.id).crop for page in workspace.pages}
    interior = [crops["02"], crops["03"], crops["04"]]
    sizes = {(crop.w, crop.h) for crop in interior}
    assert len(sizes) == 1, f"interior pages differ: {sizes}"
    # The sheet was drawn rotated by +0.5, so the correction is -0.5.
    assert workspace.transform("02").angle == pytest.approx(-0.5, abs=0.15)


def test_generate_single_page_can_fit_previous(workspace: Workspace) -> None:
    job = Job("test")
    align.generate(workspace, GenerateRequest(scope="all", sizePolicy="uniform"), job)
    reference = workspace.transform("02").crop
    align.generate(
        workspace,
        GenerateRequest(scope="page", pageIds=["03"], sizeMode="previous"),
        job,
    )
    fitted = workspace.transform("03").crop
    assert (fitted.w, fitted.h) == (reference.w, reference.h)


def test_generate_single_page_can_fit_next(workspace: Workspace) -> None:
    job = Job("test")
    align.generate(workspace, GenerateRequest(scope="all", sizePolicy="uniform"), job)
    reference = workspace.transform("04").crop
    align.generate(
        workspace,
        GenerateRequest(scope="page", pageIds=["03"], sizeMode="next"),
        job,
    )
    fitted = workspace.transform("03").crop
    assert (fitted.w, fitted.h) == (reference.w, reference.h)


def test_generate_single_page_can_fit_a_custom_size(workspace: Workspace) -> None:
    job = Job("test")
    align.generate(
        workspace,
        GenerateRequest(scope="page", pageIds=["02"], sizeMode="custom", customSize=SizeSpec(w=300, h=500)),
        job,
    )
    fitted = workspace.transform("02").crop
    assert (fitted.w, fitted.h) == (300, 500)


def test_custom_size_is_required_for_the_custom_mode(workspace: Workspace) -> None:
    with pytest.raises(ValueError):
        align.generate(
            workspace,
            GenerateRequest(scope="page", pageIds=["02"], sizeMode="custom"),
            Job("test"),
        )


def test_any_size_keeps_the_detected_crop(workspace: Workspace) -> None:
    job = Job("test")
    align.generate(workspace, GenerateRequest(scope="page", pageIds=["02"], sizeMode="any"), job)
    fitted = workspace.transform("02").crop
    # Page paper is 420x620 in the fixture; the detection is within a few pixels.
    assert 410 <= fitted.w <= 430 and 610 <= fitted.h <= 630


def test_export_writes_png_with_dpi_and_refuses_overwrite(workspace: Workspace) -> None:
    job = Job("test")
    align.generate(workspace, GenerateRequest(scope="all"), job)

    result = align.export(workspace, ExportRequest(pageIds=["02"]), job)
    out = Path(result["outDir"]) / "02.png"
    assert out.is_file()
    with Image.open(out) as image:
        assert image.format == "PNG"
        assert image.info["dpi"][0] == pytest.approx(600, abs=1)
        crop = workspace.transform("02").crop
        assert image.size == (crop.w, crop.h)

    with pytest.raises(FileExistsError):
        align.export(workspace, ExportRequest(pageIds=["02"]), job)

    align.export(workspace, ExportRequest(pageIds=["02"], overwrite=True), job)
    assert out.is_file()


def test_page_source_version_versions_preview_urls(tmp_path: Path) -> None:
    """Page ids restart per workspace, so preview URLs need the file stamp."""
    scan = tmp_path / "scan"
    scan.mkdir()
    write_page(scan / "01.png", (300, 400), (0, 0), 0.0)
    first = Workspace(tmp_path).info().pages[0]
    assert first.sourceVersion

    # A different scan under the same page id must get a different stamp.
    other = tmp_path / "other"
    (other / "scan").mkdir(parents=True)
    write_page(other / "scan" / "01.png", (900, 1200), (0, 0), 0.2)
    second = Workspace(other).info().pages[0]
    assert second.id == first.id
    assert second.sourceVersion != first.sourceVersion

    # Rewriting the same path also changes it, so a replaced scan is re-fetched.
    write_page(scan / "01.png", (300, 400), (2, 2), 0.3)
    again = Workspace(tmp_path).info().pages[0]
    assert again.sourceVersion != first.sourceVersion


def test_gray_preview_supports_non_ascii_workspace_path(tmp_path: Path) -> None:
    root = tmp_path / "日本語"
    scan = root / "scan"
    scan.mkdir(parents=True)
    write_page(scan / "01.png", (420, 620), (0, 0), 0.0)

    preview, _ = Workspace(root).gray_preview("01")

    assert preview.shape == (860, 660)
    assert preview.dtype == np.uint8
