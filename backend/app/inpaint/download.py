"""Weight and runtime downloads for the inpainting models.

The direct models are small Torch checkpoints. RORem and FLUX.2 Klein are GGUF
diffusion models and run through ``stable-diffusion.cpp``; its CLI is downloaded
as a release archive instead of rebuilding it here. Nothing is imported or
loaded until a caller explicitly downloads or runs a model.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import config

SD_CLI_VERSION = "master-1086-465adf3"
SD_CLI_ARCHIVES = (
    (
        "https://github.com/leejet/stable-diffusion.cpp/releases/download/"
        f"{SD_CLI_VERSION}/sd-master-465adf3-bin-win-cuda12-x64.zip",
        "d775bff22f7677af664c198d0d978098990bf45525aa538bb7f630f8329ea5ad",
    ),
    (
        "https://github.com/leejet/stable-diffusion.cpp/releases/download/"
        f"{SD_CLI_VERSION}/cudart-sd-bin-win-cu12-x64.zip",
        "fe20366827d357c00797eebb58244dddab7fd9a348d70090c3871004c320f38d",
    ),
)


@dataclass(frozen=True)
class ModelFile:
    repo: str
    filename: str
    label: str

    def local_path(self) -> Path:
        return config.inpaint_dir() / self.repo.replace("/", "--") / self.filename


LAMA = ModelFile("mayocream/lama-manga", "lama-manga.safetensors", "LaMa Manga")
AOT = ModelFile("mayocream/aot-inpainting", "model.safetensors", "AOT Inpainting")

ROREM_FILES = (
    ModelFile(
        "mayocream/RORem-mixed-GGUF",
        "sdxl-version-marker.safetensors",
        "SDXL version marker",
    ),
    ModelFile(
        "mayocream/RORem-mixed-GGUF",
        "rorem-mixed-unet-q4_K.gguf",
        "RORem mixed UNet",
    ),
    ModelFile(
        "diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        "vae/diffusion_pytorch_model.fp16.safetensors",
        "SDXL inpainting VAE",
    ),
    ModelFile(
        "diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        "text_encoder/model.fp16.safetensors",
        "SDXL CLIP-L",
    ),
    ModelFile(
        "diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        "text_encoder_2/model.fp16.safetensors",
        "SDXL CLIP-G",
    ),
)

FLUX2_FILES = (
    ModelFile(
        "unsloth/FLUX.2-klein-4B-GGUF",
        "flux-2-klein-4b-Q4_K_M.gguf",
        "FLUX.2 Klein transformer",
    ),
    ModelFile(
        "black-forest-labs/FLUX.2-small-decoder",
        "full_encoder_small_decoder.safetensors",
        "FLUX.2 VAE",
    ),
    ModelFile(
        "unsloth/Qwen3-4B-GGUF",
        "Qwen3-4B-Q4_K_M.gguf",
        "FLUX.2 text encoder",
    ),
)


def _huggingface_download(file: ModelFile) -> Path:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError(
            "huggingface_hub is missing; install backend/requirements-vision.txt"
        ) from exc
    repo_root = config.inpaint_dir() / file.repo.replace("/", "--")
    repo_root.mkdir(parents=True, exist_ok=True)
    return Path(
        hf_hub_download(
            repo_id=file.repo,
            filename=file.filename,
            local_dir=str(repo_root),
        )
    )


def ensure_file(file: ModelFile) -> Path:
    path = file.local_path()
    if path.is_file():
        return path
    return _huggingface_download(file)


def ensure_files(files: tuple[ModelFile, ...]) -> list[Path]:
    return [ensure_file(file) for file in files]


def ensure_sd_cli() -> Path:
    """Download and extract the pinned stable-diffusion.cpp Windows build."""
    installed = config.inpaint_dir() / "sd-cpp" / "sd-cli.exe"
    if installed.is_file():
        return installed
    if os.name != "nt":
        raise RuntimeError(
            "the managed stable-diffusion.cpp runtime is Windows-only; "
            "set INPAINT_SD_CLI to a local sd-cli binary"
        )

    root = config.inpaint_dir() / "sd-cpp"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        extracted = Path(temp) / "extracted"
        extracted.mkdir()
        for url, expected in SD_CLI_ARCHIVES:
            archive = Path(temp) / "archive.zip"
            _download(url, archive)
            digest = _sha256(archive)
            if digest != expected:
                raise RuntimeError(
                    f"stable-diffusion.cpp archive checksum mismatch: {digest}"
                )
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(extracted)
            archive.unlink()
        found = next(extracted.rglob("sd-cli.exe"), None)
        if found is None:
            raise RuntimeError("sd-cli.exe is missing from the release archive")
        installed.parent.mkdir(parents=True, exist_ok=True)
        sources = [found.parent]
        if extracted not in sources:
            sources.append(extracted)
        for source in sources:
            for item in source.iterdir():
                if item.is_dir():
                    continue
                destination = installed.parent / item.name
                shutil.copy2(item, destination)
    return installed


def _download(url: str, target: Path) -> None:
    import httpx

    part = target.with_suffix(target.suffix + ".part")
    with httpx.stream(
        "GET", url, follow_redirects=True, timeout=httpx.Timeout(60.0, read=180.0)
    ) as response:
        response.raise_for_status()
        with part.open("wb") as handle:
            for chunk in response.iter_bytes(1024 * 1024):
                handle.write(chunk)
    part.replace(target)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(models: tuple[str, ...] = ("lama", "aot", "rorem", "flux2")) -> None:
    if "lama" in models:
        print("LaMa Manga:", ensure_file(LAMA), flush=True)
    if "aot" in models:
        print("AOT Inpainting:", ensure_file(AOT), flush=True)
    if "rorem" in models or "flux2" in models:
        print("stable-diffusion.cpp runtime:", ensure_sd_cli(), flush=True)
    if "rorem" in models:
        for path in ensure_files(ROREM_FILES):
            print("RORem:", path, flush=True)
    if "flux2" in models:
        for path in ensure_files(FLUX2_FILES):
            print("FLUX.2 Klein:", path, flush=True)
