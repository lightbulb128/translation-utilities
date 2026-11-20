"""Weight and runtime downloads for the inpainting models.

The direct models are small Torch checkpoints. RORem/FLUX.2 use GGUF and FLUX.3
uses the sd.cpp author's GGUF conversion of the FLUX.3 transformer (the ComfyUI
INT8 ConvRot single file is not readable by ``stable-diffusion.cpp``) plus the BFL
VAE/text encoder and an outpaint LoRA; its CLI is downloaded as a release archive
instead of rebuilding it here. Nothing is imported or loaded until a caller
explicitly downloads or runs a model.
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

SD_CLI_VERSION = config.SD_CLI_VERSION
SD_CLI_ARCHIVES = (
    (
        "https://github.com/leejet/stable-diffusion.cpp/releases/download/"
        f"{SD_CLI_VERSION}/sd-master-5dcfa79-bin-win-cuda12-x64.zip",
        "c7132d6f7e36dee6c39d3d51e8970470c615e5c9c8db498d6f73d5c14b4b1f5d",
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

FLUX3_FILES = (
    ModelFile(
        "leejet/flux-3-image-klein-GGUF",
        "flux3-image-klein-Q4_K.gguf",
        "FLUX.3 Image Klein Q4_K transformer",
    ),
    ModelFile(
        "black-forest-labs/flux-3-image-klein-comfy",
        "vae/flux2-vae.safetensors",
        "FLUX.2 VAE for FLUX.3 Image Klein",
    ),
    ModelFile(
        "black-forest-labs/flux-3-image-klein-comfy",
        "text_encoders/qwen3vl_4b_int8_convrot.safetensors",
        "FLUX.3 Qwen3-VL 4B INT8 ConvRot text encoder",
    ),
    ModelFile(
        "ausboss/FLUX-3-Image-Klein-Outpaint-LoRA",
        "flux-3-image-klein-outpaint.safetensors",
        "FLUX.3 Image Klein Outpaint LoRA",
    ),
)

FLUX3_PUP_FILES = tuple(
    ModelFile("rekuen/flux-3-image-klein-pup-GGUF", name, label)
    for name, label in (
        ("flux-3-image-klein-pup-Q4_K_M.gguf", "FLUX.3 prompt upsampler Q4_K_M"),
        ("mmproj-flux-3-image-klein-pup-F16.gguf", "FLUX.3 prompt upsampler vision projector"),
        ("system_prompts.json", "FLUX.3 prompt upsampler instructions"),
    )
)
PUP_RUNTIME_SHA256 = "68bae992c8e92198282ca7f1abd1ae121bffd72d0401f45155f3cf563350bfcd"


def ensure_pup_runtime() -> Path:
    installed = config.pup_cli_path()
    if installed is not None:
        return installed
    if os.name != "nt":
        raise RuntimeError("the managed FLUX.3 prompt upsampler runtime requires Windows")
    root = config.inpaint_dir() / "llama-cpp"
    root.mkdir(parents=True, exist_ok=True)
    version = config.PUP_RUNTIME_VERSION
    with tempfile.TemporaryDirectory(dir=root) as temp:
        archive = Path(temp) / "runtime.zip"
        _download(
            f"https://github.com/ggml-org/llama.cpp/releases/download/{version}/"
            f"llama-{version}-bin-win-vulkan-x64.zip",
            archive,
        )
        if _sha256(archive) != PUP_RUNTIME_SHA256:
            raise RuntimeError("FLUX.3 prompt upsampler runtime checksum mismatch")
        extracted = Path(temp) / "extracted"
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(extracted)
        server = next(extracted.rglob("llama-server.exe"), None)
        if server is None:
            raise RuntimeError("llama-server.exe is missing from the upsampler runtime")
        destination = root / version
        destination.mkdir(exist_ok=True)
        # Publish the entrypoint last so an interrupted copy is not considered ready.
        for item in server.parent.iterdir():
            if item.is_file() and item != server:
                shutil.copy2(item, destination / item.name)
        shutil.copy2(server, destination / server.name)
    return destination / "llama-server.exe"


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
    runtime_root = config.inpaint_dir() / "sd-cpp"
    version_dir = runtime_root / SD_CLI_VERSION
    installed = version_dir / "sd-cli.exe"
    version_file = installed.parent / "runtime-version.txt"
    try:
        installed_version = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        installed_version = ""
    if installed.is_file() and installed_version == SD_CLI_VERSION:
        return installed
    if os.name != "nt":
        raise RuntimeError(
            "the managed stable-diffusion.cpp runtime is Windows-only; "
            "set config.json inpaint.sdCli to a local sd-cli binary"
        )

    runtime_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime_root) as temp:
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
    version_file.write_text(SD_CLI_VERSION + "\n", encoding="utf-8")
    return installed


def ensure_sd_server() -> Path | None:
    """The ``sd-server`` binary shipped next to the pinned ``sd-cli``, when present."""
    cli = config.sd_cli_path()
    if cli is None:
        return None
    name = "sd-server.exe" if os.name == "nt" else "sd-server"
    candidate = cli.with_name(name)
    return candidate if candidate.is_file() else None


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


def download(
    models: tuple[str, ...] = ("lama", "aot", "rorem", "flux2", "flux3"),
    *, upsample_prompt: bool = False,
) -> None:
    if "lama" in models:
        print("LaMa Manga:", ensure_file(LAMA), flush=True)
    if "aot" in models:
        print("AOT Inpainting:", ensure_file(AOT), flush=True)
    if any(model in models for model in ("rorem", "flux2", "flux3")):
        print("stable-diffusion.cpp runtime:", ensure_sd_cli(), flush=True)
    if "rorem" in models:
        for path in ensure_files(ROREM_FILES):
            print("RORem:", path, flush=True)
    if "flux2" in models:
        for path in ensure_files(FLUX2_FILES):
            print("FLUX.2 Klein:", path, flush=True)
    if "flux3" in models:
        for path in ensure_files(FLUX3_FILES):
            print("FLUX.3 Image Klein:", path, flush=True)
        if upsample_prompt:
            for path in ensure_files(FLUX3_PUP_FILES):
                print("FLUX.3 prompt upsampler:", path, flush=True)
            print("FLUX.3 prompt upsampler runtime:", ensure_pup_runtime(), flush=True)
