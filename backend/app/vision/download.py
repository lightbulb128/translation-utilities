"""Prefetch local vision weights without loading inference models."""

from __future__ import annotations

from dotenv import load_dotenv

from . import layout, ocr
from .config import ROOT, model_dir


def download_models() -> None:
    load_dotenv(ROOT / ".env")
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise SystemExit(
            "huggingface_hub is missing. From the repository root, run: "
            r".\.venv\Scripts\python.exe -m pip install -r backend\requirements-vision.txt"
        ) from exc

    print(f"Downloading local models into {model_dir()}", flush=True)
    print(f"Koharu: {layout.REPO_ID}", flush=True)
    layout.download_weights()
    print(f"Baberu OCR: {ocr.BABERU_REPO}", flush=True)
    ocr.BaberuRecognizer().download_weights()
    print(f"Manga OCR: {ocr.MANGA_REPO}", flush=True)
    snapshot_download(
        repo_id=ocr.MANGA_REPO,
        cache_dir=str(model_dir() / "hf"),
        allow_patterns=["*.json", "*.txt", "*.safetensors", "*.model"],
    )
    print("All local model downloads complete.", flush=True)


if __name__ == "__main__":
    download_models()
