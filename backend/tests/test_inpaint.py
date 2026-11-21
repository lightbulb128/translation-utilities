from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import inpaint_api
from app.inpaint import pipeline


def _png(array: np.ndarray) -> str:
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _image(size=(64, 48), color=(90, 120, 150)) -> np.ndarray:
    return np.full((size[1], size[0], 3), color, dtype=np.uint8)


def _mask(rectangles: list[tuple[int, int, int, int]], size=(64, 48)) -> np.ndarray:
    mask = np.zeros((size[1], size[0]), dtype=np.uint8)
    for left, top, right, bottom in rectangles:
        mask[top:bottom, left:right] = 255
    return mask


def test_plan_tiles_merges_small_components_and_splits_large_ones() -> None:
    mask = _mask([(4, 4, 24, 20), (30, 4, 50, 20), (0, 64, 700, 150)], size=(760, 200))
    _, tiles = pipeline.plan_tiles(mask, tile_size=512, context=32)

    assert any(len(tile.labels) == 2 for tile in tiles)
    split = [tile for tile in tiles if tile.labels == [3]]
    assert len(split) >= 2
    assert all(tile.core[2] - tile.core[0] <= 512 for tile in split)
    assert all(tile.crop[0] <= tile.core[0] and tile.crop[2] >= tile.core[2] for tile in split)


@pytest.mark.parametrize("size,count,input_side", [(512, 4, 768), (1024, 1, 1280)])
def test_tile_core_size_controls_actual_inference_crops(size, count, input_side):
    source = _image((1536, 1536))
    mask = _mask([(256, 256, 1280, 1280)], (1536, 1536))
    seen = []

    def infer(image, tile_mask):
        seen.append(image.shape)
        return np.full_like(image, 255)

    result = pipeline.inpaint_tiled(source, mask, infer, tile_size=size, flat_fill=False)
    assert seen == [(input_side, input_side, 3)] * count
    assert np.all(result[mask >= 127] == 255)
    assert np.array_equal(result[mask < 127], source[mask < 127])


def test_inpaint_tiled_only_writes_masked_pixels() -> None:
    source = _image()
    mask = _mask([(8, 8, 24, 24)])
    seen: list[tuple[tuple[int, ...], tuple[int, ...]]] = []

    def infer(image, tile_mask):
        seen.append((image.shape, tile_mask.shape))
        return np.full_like(image, 255)

    result = pipeline.inpaint_tiled(source, mask, infer, tile_size=512, context=16, flat_fill=False)

    assert seen
    assert np.all(result[mask >= 127] == 255)
    assert np.all(result[mask < 127] == source[mask < 127])


def test_inpaint_tiled_returns_the_source_for_an_empty_mask() -> None:
    source = _image()
    mask = np.zeros(source.shape[:2], dtype=np.uint8)
    result = pipeline.inpaint_tiled(source, mask, lambda image, _mask: image + 1)
    assert np.array_equal(result, source)


def test_terminal_progress_bar_shows_tile_count_and_finishes_on_tty() -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    terminal = Terminal()
    with pipeline._TerminalProgress("LaMa", 2, terminal) as progress:
        pipeline.report_progress("sampling 3/4")
        progress.advance()
        progress.advance()

    output = terminal.getvalue()
    assert "LaMa" in output
    assert "sampling 3/4" in output
    assert "1/2 tiles" in output
    assert "2/2 tiles" in output
    assert output.endswith("\n")
    # The per-stage text is scoped to the bar and must not leak into a later one.
    pipeline.report_progress("sampling")
    assert terminal.getvalue() == output


def test_terminal_progress_bar_shows_the_model_stage_without_counts() -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    terminal = Terminal()
    with pipeline._TerminalProgress("FLUX.3", 1, terminal) as progress:
        pipeline.report_progress("vae_decode")
        progress.advance()
    assert "vae_decode" in terminal.getvalue().replace("\r", "\n")


def test_terminal_progress_bar_renders_a_step_bar_for_counted_stages() -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    terminal = Terminal()
    with pipeline._TerminalProgress("FLUX.3", 1, terminal) as progress:
        pipeline.report_progress("sampling", "", 2, 4, "steps")
        pipeline.report_progress("sampling", "", 3, 4, "steps")
        progress.advance()
    output = terminal.getvalue().replace("\r", "\n")
    assert "sampling" in output
    assert "2/4" in output
    assert "3/4" in output


def test_terminal_progress_bar_is_quiet_when_output_is_redirected() -> None:
    terminal = io.StringIO()
    with pipeline._TerminalProgress("LaMa", 1, terminal) as progress:
        pipeline.report_progress("sampling", "", 3, 4, "steps")
        progress.advance()
    pipeline.report_progress("sampling", "", 4, 4, "steps")
    assert terminal.getvalue() == ""


def test_flat_fill_replaces_a_mask_on_a_uniform_background() -> None:
    source = _image(color=(210, 210, 210))
    source[8:24, 8:24] = 0
    mask = _mask([(8, 8, 24, 24)])

    def fail(_image, _mask):
        raise AssertionError("a uniform balloon must not run the model")

    result = pipeline.inpaint_tiled(source, mask, fail)
    assert np.all(result[8:24, 8:24] == 210)
    outside = mask < 127
    assert np.array_equal(result[outside], source[outside])


def test_flat_fill_keeps_textured_regions_for_the_model() -> None:
    source = _image(color=(210, 210, 210))
    source[4:40, 4:40] = np.random.default_rng(0).integers(0, 255, (36, 36, 3), dtype=np.uint8)
    mask = _mask([(8, 8, 24, 24)])
    seen: list[bool] = []

    def infer(image, _mask):
        seen.append(True)
        return np.full_like(image, 255)

    result = pipeline.inpaint_tiled(source, mask, infer)
    assert seen
    assert np.all(result[mask >= 127] == 255)


def test_remove_endpoint_returns_a_png(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _image()
    mask = _mask([(8, 8, 24, 24)])

    def fake_remove(image, mask_value, model, options):
        assert model == "lama"
        assert options["tileSize"] == 256
        output = image.copy()
        output[mask_value >= 127] = 255
        return output

    monkeypatch.setattr(inpaint_api, "remove_mask", fake_remove)
    response = client.post(
        "/api/inpaint/remove",
        json={"model": "lama", "image": _png(source), "mask": _png(mask), "tileSize": 256},
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["width"], body["height"], body["model"]) == (64, 48, "lama")
    result = Image.open(io.BytesIO(base64.b64decode(body["image"]))).convert("RGB")
    assert result.getpixel((10, 10)) == (255, 255, 255)
    assert result.getpixel((0, 0)) == (90, 120, 150)


def test_remove_endpoint_rejects_an_unknown_model(client: TestClient) -> None:
    response = client.post(
        "/api/inpaint/remove",
        json={"image": _png(_image()), "mask": _png(_mask([(1, 1, 4, 4)])), "model": "nope"},
    )
    assert response.status_code == 422


def test_remove_endpoint_rejects_a_mismatched_mask(client: TestClient) -> None:
    response = client.post(
        "/api/inpaint/remove",
        json={"image": _png(_image()), "mask": _png(_mask([(1, 1, 4, 4)], size=(32, 32))), "model": "lama"},
    )
    assert response.status_code == 422
    assert "dimensions" in response.json()["detail"]


def test_remove_endpoint_reports_an_unavailable_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.inpaint import InpaintUnavailable

    def missing(*_args, **_kwargs):
        raise InpaintUnavailable("torch is missing")

    monkeypatch.setattr(inpaint_api, "remove_mask", missing)
    response = client.post(
        "/api/inpaint/remove",
        json={"image": _png(_image()), "mask": _png(_mask([(1, 1, 4, 4)])), "model": "rorem"},
    )
    assert response.status_code == 503
    assert "torch is missing" in response.json()["detail"]


def test_status_lists_all_five_models(client: TestClient) -> None:
    body = client.get("/api/inpaint/status").json()
    assert [item["id"] for item in body["models"]] == ["lama", "aot", "rorem", "flux2", "flux3"]
    assert body["defaults"]["tileSize"] == 512


def test_flux_command_carries_the_mask_and_reference(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app.inpaint import sd_cpp

    seen: dict[str, list[str]] = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        output = Path(command[command.index("--output") + 1])
        import cv2

        cv2.imwrite(str(output), np.full((48, 64, 3), 255, dtype=np.uint8))

        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        return Completed()

    monkeypatch.setattr(sd_cpp, "ensure_sd_cli", lambda: tmp_path / "sd-cli.exe")
    monkeypatch.setattr(
        sd_cpp,
        "ensure_files",
        lambda files: [tmp_path / f"file{index}.gguf" for index, _ in enumerate(files)],
    )
    monkeypatch.setattr(sd_cpp.subprocess, "run", fake_run)
    source = _image()
    mask = _mask([(8, 8, 24, 24)])
    result = sd_cpp.SdCppModel("flux2").run(source, mask, {"prompt": "erase the letters"})

    command = seen["command"]
    assert "--init-img" in command and "--mask" in command and "--ref-image" in command
    assert command[command.index("--scheduler") + 1] == "flux2"
    assert command[command.index("--prompt") + 1] == "erase the letters"
    assert np.all(result[mask >= 127] == 255)
    assert np.all(result[mask < 127] == source[mask < 127])


@pytest.mark.parametrize("expand_prompt", [False, True])
def test_flux3_command_uses_flux3_assets_and_edit_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, expand_prompt: bool,
) -> None:
    from app.inpaint import sd_cpp
    from app.inpaint import upsample

    expanded = []

    def expand(image, prompt, timeout):
        expanded.append(prompt)
        assert prompt == "remove lettering"
        assert np.array_equal(image, _image())
        return "Expanded image-conditioned edit caption"

    monkeypatch.setattr(upsample, "upsample", expand)

    seen: dict[str, list[str]] = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        output = Path(command[command.index("--output") + 1])
        import cv2

        cv2.imwrite(str(output), np.full((48, 64, 3), 255, dtype=np.uint8))

        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        return Completed()

    monkeypatch.setattr(sd_cpp, "ensure_sd_cli", lambda: tmp_path / "sd-cli.exe")
    monkeypatch.setattr(
        sd_cpp,
        "ensure_files",
        lambda files: [file.local_path() for file in files],
    )
    monkeypatch.setattr(sd_cpp.subprocess, "run", fake_run)
    source = _image()
    mask = _mask([(8, 8, 24, 24)])
    result = sd_cpp.SdCppModel("flux3").run(
        source, mask, {"prompt": "remove lettering", "upsamplePrompt": expand_prompt},
    )

    command = seen["command"]
    assert command[command.index("--diffusion-model") + 1] == str(sd_cpp.FLUX3_FILES[0].local_path())
    assert command[command.index("--vae") + 1] == str(sd_cpp.FLUX3_FILES[1].local_path())
    assert command[command.index("--llm") + 1] == str(sd_cpp.FLUX3_FILES[2].local_path())
    assert "--init-img" not in command and "--mask" not in command and "--ref-image" in command
    assert command[command.index("--scheduler") + 1] == "simple"
    assert command[command.index("--steps") + 1] == "16"
    assert command[command.index("--cfg-scale") + 1] == "1.0"
    prompt = command[command.index("--prompt") + 1]
    assert sd_cpp.config.FLUX3_INSTRUCTION in prompt
    assert ("Expanded image-conditioned edit caption" if expand_prompt else "remove lettering") in prompt
    assert len(expanded) == int(expand_prompt)
    assert f"<lora:{sd_cpp.FLUX3_FILES[3].local_path().stem}:1.5>" in prompt
    assert command[command.index("--lora-model-dir") + 1] == str(sd_cpp.FLUX3_FILES[3].local_path().parent)
    assert command[command.index("--lora-apply-mode") + 1] == "at_runtime"
    assert command[command.index("--vae-format") + 1] == "flux2"
    assert command[command.index("--flow-shift") + 1] == "6.93"
    assert "--offload-to-cpu" in command
    assert result.shape == source.shape
    assert np.all(result[mask < 127] == source[mask < 127])


def test_managed_sd_cli_requires_the_pinned_runtime_version(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import shutil

    from app.inpaint import config

    root = tmp_path / "models"
    managed = root / "inpaint" / "sd-cpp" / config.SD_CLI_VERSION / "sd-cli.exe"
    managed.parent.mkdir(parents=True)
    managed.touch()
    monkeypatch.setattr(config, "model_dir", lambda: root)
    monkeypatch.setattr(shutil, "which", lambda _name: None)

    assert config.sd_cli_path() is None
    (managed.parent / "runtime-version.txt").write_text(config.SD_CLI_VERSION, encoding="utf-8")
    assert config.sd_cli_path() == managed


def test_rorem_uses_square_resolution_and_default_prompts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app.inpaint import sd_cpp

    seen: dict[str, list[str]] = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        output = Path(command[command.index("--output") + 1])
        import cv2

        cv2.imwrite(str(output), np.full((512, 512, 3), 240, dtype=np.uint8))

        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        return Completed()

    monkeypatch.setattr(sd_cpp, "ensure_sd_cli", lambda: tmp_path / "sd-cli.exe")
    monkeypatch.setattr(
        sd_cpp,
        "ensure_files",
        lambda files: [tmp_path / f"file{index}.gguf" for index, _ in enumerate(files)],
    )
    monkeypatch.setattr(sd_cpp.subprocess, "run", fake_run)
    result = sd_cpp.SdCppModel("rorem").run(_image((64, 48)), _mask([(8, 8, 24, 24)], (64, 48)), {})

    command = seen["command"]
    assert command[command.index("--width") + 1] == "512"
    assert command[command.index("--height") + 1] == "512"
    assert "--clip_l" in command and "--clip_g" in command
    assert command[command.index("--negative-prompt") + 1] == sd_cpp.config.DEFAULT_ROREM_NEGATIVE
    assert result.shape[:2] == (48, 64)


@pytest.fixture()
def client() -> TestClient:
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(inpaint_api.router)
    return TestClient(app)
