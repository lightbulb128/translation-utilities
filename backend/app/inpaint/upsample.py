"""Image-conditioned FLUX.3 captions, using the specialized Q4_K_M upsampler."""

from __future__ import annotations

import base64
import io
import json
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .download import FLUX3_PUP_FILES, ensure_files, ensure_pup_runtime

UPSAMPLE_VERSION = 1
MAX_TOKENS = 3584


def _reference(image: np.ndarray) -> str:
    source = Image.fromarray(image).convert("RGB")
    width, height = source.size
    scale = min(1.0, (1024 * 1024 / (width * height)) ** 0.5)
    size = (
        max(32, int(width * scale) // 32 * 32),
        max(32, int(height * scale) // 32 * 32),
    )
    if source.size != size:
        source = source.resize(size, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    source.save(buffer, format="JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _caption(body: dict) -> str:
    choices = body.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise RuntimeError("FLUX.3 prompt upsampler returned invalid choices")
    choice = choices[0]
    if choice.get("finish_reason") != "stop":
        raise RuntimeError("FLUX.3 prompt upsampler did not finish its caption")
    message = choice.get("message")
    text = message.get("content") if isinstance(message, dict) else None
    if not isinstance(text, str) or not text.strip() or "<think>" in text:
        raise RuntimeError("FLUX.3 prompt upsampler returned an empty or invalid caption")
    return text.strip()


def upsample(image: np.ndarray, prompt: str, timeout: float = 1800) -> str:
    """Run one local edit caption; release all model memory before returning."""
    import httpx

    try:
        executable = ensure_pup_runtime()
        model, projector, prompts_path = ensure_files(FLUX3_PUP_FILES)
        prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    except (httpx.HTTPError, OSError, ValueError) as exc:
        raise RuntimeError(f"FLUX.3 prompt upsampler assets could not be loaded: {exc}") from exc
    system = prompts.get("i2i")
    if not isinstance(system, str) or not system.strip():
        raise RuntimeError("FLUX.3 prompt upsampler is missing its editing instructions")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    key = secrets.token_hex(32)
    command = [
        str(executable), "--model", str(model), "--mmproj", str(projector),
        "--host", "127.0.0.1", "--port", str(port), "--api-key", key,
        "--ctx-size", "8192", "--parallel", "1", "--n-gpu-layers", "auto",
        "--jinja", "--reasoning", "off", "--no-webui",
    ]
    payload = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": _reference(image)}},
                {"type": "text", "text": (
                    "Reference images follow in order (the first image, the second image, ...).\n"
                    f"User request: {prompt}\nOutput the caption."
                )},
            ]},
        ],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0, "top_p": 0.95, "top_k": 20, "min_p": 0,
        "repeat_penalty": 1.0, "presence_penalty": 0, "max_tokens": MAX_TOKENS,
        "stream": False, "stop": ["<|im_end|>", "<|endoftext|>"],
    }
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryDirectory(prefix="flux3-pup-") as directory:
        with (Path(directory) / "runtime.log").open("w+b") as log:
            process = subprocess.Popen(
                command, cwd=executable.parent, stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                with httpx.Client(
                    base_url=f"http://127.0.0.1:{port}", trust_env=False,
                    headers={"Authorization": f"Bearer {key}"},
                ) as client:
                    while True:
                        if process.poll() is not None:
                            log.seek(0, io.SEEK_END)
                            log.seek(max(0, log.tell() - 2000))
                            detail = log.read().decode("utf-8", errors="replace").replace(key, "[redacted]").strip()
                            raise RuntimeError(
                                f"FLUX.3 prompt upsampler exited during startup ({process.returncode}); "
                                f"{detail or 'check available memory and GPU driver support'}"
                            )
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise RuntimeError("FLUX.3 prompt upsampler timed out while loading")
                        try:
                            response = client.get("/health", timeout=min(2.0, remaining))
                        except (httpx.ConnectError, httpx.TimeoutException):
                            time.sleep(min(0.1, remaining))
                            continue
                        if response.status_code == 200:
                            break
                        if response.status_code != 503:
                            raise RuntimeError(
                                f"FLUX.3 prompt upsampler health failed: HTTP {response.status_code}"
                            )
                        time.sleep(min(0.1, remaining))
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise RuntimeError("FLUX.3 prompt upsampler timed out")
                    response = client.post("/v1/chat/completions", json=payload, timeout=remaining)
                    response.raise_for_status()
                    body = response.json()
                    if not isinstance(body, dict):
                        raise RuntimeError("FLUX.3 prompt upsampler returned an invalid response")
                    return _caption(body)
            except (httpx.HTTPError, ValueError) as exc:
                raise RuntimeError(f"FLUX.3 prompt upsampler request failed: {exc}") from exc
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
