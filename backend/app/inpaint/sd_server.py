"""Resident stable-diffusion.cpp server for FLUX.2 and FLUX.3.

Both FLUX models are loaded once and stay in GPU memory between requests. Each
generation sends ``/sdcpp/v1/models/load`` first; the server answers
``already_loaded`` while that exact selection is resident, so only a real model
change pays for an unload and reload. LaMa/AOT never reach this server and RORem
stays on the one-shot CLI, so no small model can evict a resident FLUX model.

The same server is shared by every Python process that can reach it (the app and
the Photoshop sidecar) through a session file. The process that started it owns
it: it stops it on exit, and a watchdog stops it if that process crashes.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import config, pipeline
from .download import FLUX2_FILES, FLUX3_FILES, ensure_files, ensure_sd_server

SERVED = ("flux2", "flux3")

# Built-in recipes of the pinned runtime; only the file selection is ours.
RECIPES = {"flux2": "flux2-klein-4b", "flux3": "flux3-klein"}

READY_TIMEOUT = 180.0
LOAD_TIMEOUT = 600.0
JOB_POLL = 0.2
STATUS_TTL = 5.0

_lock = threading.RLock()
_inference = threading.Lock()
_session: "_Session | None" = None
_status_cache: tuple[float, dict] | None = None


class SdServerError(RuntimeError):
    pass


class _ModelMissing(SdServerError):
    """The server lost its context (another process unloaded it)."""


@dataclass
class _Session:
    port: int
    root: Path
    process: subprocess.Popen | None
    loaded: str | None = None
    known: set[str] = field(default_factory=set)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def available() -> bool:
    """True when the managed runtime ships the server binary."""
    return ensure_sd_server() is not None


def served(model_id: str) -> bool:
    return model_id in SERVED


# ------------------------------------------------------------------ model files


def _root() -> Path:
    root = config.inpaint_dir() / "sd-server"
    (root / "loras").mkdir(parents=True, exist_ok=True)
    return root


def _link(root: Path, category: str, source: Path) -> str:
    """Expose one weight under the server's category layout; return its file id."""
    directory = root / category
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / source.name
    try:
        current = target.stat()
        wanted = source.stat()
        if current.st_size == wanted.st_size and current.st_mtime_ns == wanted.st_mtime_ns:
            return f"{category}/{source.name}"
    except OSError:
        pass
    if target.exists():
        target.unlink()
    try:
        # A hardlink costs no extra disk and keeps the category name stable.
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return f"{category}/{source.name}"


def selection(model_id: str) -> tuple[dict[str, str], str]:
    """Server file ids for every slot plus the LoRA file name relative to ``loras/``."""
    if model_id == "flux3":
        transformer, vae, encoder, lora = ensure_files(FLUX3_FILES)
    elif model_id == "flux2":
        transformer, vae, encoder = ensure_files(FLUX2_FILES)
        lora = None
    else:
        raise SdServerError(f"{model_id} is not served by the resident runtime")
    root = _root()
    slots = {
        "diffusion_model": _link(root, "diffusion_models", transformer),
        "vae": _link(root, "vae", vae),
        "llm": _link(root, "text_encoders", encoder),
    }
    if lora is None:
        return slots, ""
    return slots, Path(_link(root, "loras", lora)).name


# ---------------------------------------------------------------- lifetime


def _state_path() -> Path:
    return config.inpaint_dir() / "sd-cpp" / "server.json"


def _read_state() -> dict | None:
    try:
        state = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def _write_state(session: _Session) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "version": config.SD_CLI_VERSION,
        "port": session.port,
        "pid": session.process.pid if session.process else None,
        "root": str(session.root),
    }
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.replace(path)


def _clear_state(port: int | None = None) -> None:
    if port is not None:
        state = _read_state()
        if state and state.get("port") != port:
            return
    with contextlib.suppress(OSError):
        _state_path().unlink()


def _client(session: _Session, read: float = 60.0):
    import httpx

    return httpx.Client(
        base_url=session.url,
        trust_env=False,
        timeout=httpx.Timeout(connect=5.0, read=read, write=read, pool=5.0),
    )


def _probe(session: _Session, timeout: float = 1.5) -> bool:
    try:
        with _client(session, read=timeout) as client:
            return client.get("/sdcpp/v1/models/status").status_code == 200
    except Exception:  # noqa: BLE001 - any transport failure means "not ours"
        return False


def _free_port() -> int:
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


@contextlib.contextmanager
def _start_lock(timeout: float = 120.0):
    """One starter across processes; the loser adopts the winner's server."""
    path = config.inpaint_dir() / "sd-cpp" / "server.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:  # pragma: no cover - the managed runtime is Windows-only
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise SdServerError("timed out waiting for another process to start the model server")
                time.sleep(0.2)
        yield
    finally:
        with contextlib.suppress(OSError, ValueError):
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _watch_parent(process: subprocess.Popen, port: int) -> None:
    """Kill the server if the process that started it dies."""
    if os.name != "nt":  # pragma: no cover - managed runtime is Windows-only
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x00100000, False, os.getpid())  # SYNCHRONIZE
        if not handle:
            return
        try:
            kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)  # INFINITE
        finally:
            kernel32.CloseHandle(handle)
        if process.poll() is None:
            process.kill()
        _clear_state(port)
    except Exception:  # noqa: BLE001 - a watchdog must never break the app
        pass


def _log_tail(root: Path, limit: int = 2000) -> str:
    try:
        text = (root / ".server.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:].strip()


def _spawn() -> _Session:
    executable = ensure_sd_server()
    if executable is None:
        raise SdServerError("sd-server is missing from the stable-diffusion.cpp runtime")
    root = _root()
    port = _free_port()
    command = [
        str(executable),
        "--model-dir", str(root),
        "--lora-model-dir", str(root / "loras"),
        "--vae-format", "flux2",
        "--listen-ip", "127.0.0.1",
        "--listen-port", str(port),
        "--log-level", "warn",
    ]
    log_path = root / ".server.log"
    with log_path.open("ab") as log:
        process = subprocess.Popen(
            command, cwd=str(executable.parent), stdout=log, stderr=log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    session = _Session(port=port, root=root, process=process)
    deadline = time.monotonic() + READY_TIMEOUT
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SdServerError(
                f"stable-diffusion.cpp server exited during startup ({process.returncode}): "
                f"{_log_tail(root) or 'no output'}"
            )
        if _probe(session):
            break
        time.sleep(0.2)
    else:
        process.kill()
        raise SdServerError("stable-diffusion.cpp server did not become ready")
    _write_state(session)
    threading.Thread(target=_watch_parent, args=(process, port), daemon=True).start()
    return session


def _adopt() -> _Session | None:
    state = _read_state()
    if not state or state.get("version") != config.SD_CLI_VERSION:
        return None
    try:
        session = _Session(port=int(state["port"]), root=Path(state["root"]), process=None)
    except (KeyError, TypeError, ValueError):
        return None
    if _probe(session):
        return session
    _clear_state(session.port)
    return None


def ensure_session() -> _Session:
    """The running server, starting or adopting one when needed."""
    global _session
    with _lock:
        if _session is not None and _probe(_session):
            return _session
        _session = None
        adopted = _adopt()
        if adopted is not None:
            _session = adopted
            return adopted
        with _start_lock():
            adopted = _adopt()
            if adopted is not None:
                _session = adopted
                return adopted
            _session = _spawn()
            return _session


def _stop(session: _Session) -> None:
    with contextlib.suppress(Exception):
        with _client(session, read=10.0) as client:
            client.post("/sdcpp/v1/models/unload", json={})
    if session.process is not None:
        if session.process.poll() is None:
            session.process.terminate()
            try:
                session.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                session.process.kill()
                session.process.wait()
        _clear_state(session.port)


def unload(model_id: str | None = None) -> None:
    """Free the resident FLUX weights; ``None`` also stops the server.

    Small models are ignored on purpose: they never share this server, so
    unloading them must not disturb a resident FLUX model.
    """
    global _session
    with _lock:
        session = _session
        if session is None:
            return
        if model_id is not None and model_id not in SERVED:
            return
        if model_id is None:
            _session = None
            _stop(session)
            return
        with contextlib.suppress(Exception):
            with _client(session, read=60.0) as client:
                client.post("/sdcpp/v1/models/unload", json={})
        session.loaded = None


def status() -> dict:
    """Cheap view for ``/api/inpaint/status``; never starts the server."""
    global _status_cache
    with _lock:
        if _session is not None:
            return {"server": True, "port": _session.port, "resident": _session.loaded}
        now = time.monotonic()
        if _status_cache and now - _status_cache[0] < STATUS_TTL:
            return _status_cache[1]
        adopted = _adopt()
        if adopted is not None:
            _status_cache = (now, {"server": True, "port": adopted.port, "resident": None})
        else:
            _status_cache = (now, {"server": False, "port": None, "resident": None})
        return _status_cache[1]


# ---------------------------------------------------------------- generation


def _load(session: _Session, model_id: str) -> _Session:
    slots, _ = selection(model_id)
    body = {"recipe": RECIPES[model_id], "models": slots}
    ids = set(slots.values())
    dead = time.monotonic() + LOAD_TIMEOUT
    refreshed = False
    with _client(session, read=LOAD_TIMEOUT) as client:
        if not ids <= session.known:
            # New hardlinks are only visible after the catalog is rescanned.
            client.post("/sdcpp/v1/models/refresh")
            session.known |= ids
        while True:
            response = client.post("/sdcpp/v1/models/load", json=body)
            if response.status_code == 200:
                break
            if response.status_code == 400 and "incorrect category" in response.text and not refreshed:
                refreshed = True
                client.post("/sdcpp/v1/models/refresh")
                session.known |= ids
                continue
            if response.status_code in (409, 503) and time.monotonic() < dead:
                # Another request is generating, or a load is already running.
                time.sleep(0.5)
                continue
            raise SdServerError(
                f"loading {model_id} failed: HTTP {response.status_code} {response.text[:400]}"
            )
    session.loaded = model_id
    return session


def _encode(image: np.ndarray) -> str:
    ok, buffer = cv2.imencode(".png", cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
    if not ok:
        raise SdServerError("could not encode an image for the model server")
    return base64.b64encode(buffer.tobytes()).decode("ascii")


def _encode_mask(mask: np.ndarray) -> str:
    ok, buffer = cv2.imencode(".png", np.where(mask >= 127, 255, 0).astype(np.uint8))
    if not ok:
        raise SdServerError("could not encode a mask for the model server")
    return base64.b64encode(buffer.tobytes()).decode("ascii")


def _seed(options: dict[str, Any]) -> int:
    seed = options.get("seed")
    return int(seed) if seed is not None else -1


def _flux2_strength(steps: int, options: dict[str, Any]) -> float:
    """Same strength quantisation the CLI path applies before sampling."""
    import math

    strength = float(options.get("strength") or 0.8)
    if strength < 1.0:
        effective = steps - math.floor(steps * (1.0 - strength))
        strength = math.nextafter(effective / steps, 0.0)
    return strength


def payload(
    model_id: str, image: np.ndarray, mask: np.ndarray | None, prompt: str,
    options: dict[str, Any],
) -> dict[str, Any]:
    """Native ``img_gen`` body mirroring the CLI arguments for that model."""
    height, width = image.shape[:2]
    body: dict[str, Any] = {
        "prompt": prompt,
        "negative_prompt": "",
        "width": width,
        "height": height,
        "seed": _seed(options),
        "batch_count": 1,
        "preview": "none",
        "output_format": "png",
    }
    if model_id == "flux3":
        _, lora = selection(model_id)
        body.update({
            "strength": 1.0,
            "ref_images": [_encode(image)],
            "ref_image_args": "resize_before_vae=false",
            "lora": [{"path": lora, "multiplier": config.FLUX3_LORA_STRENGTH}],
            "sample_params": {
                "scheduler": "simple",
                "sample_method": "euler",
                "sample_steps": int(options.get("steps") or config.FLUX3_STEPS),
                "flow_shift": config.FLUX3_FLOW_SHIFT,
                "guidance": {"txt_cfg": 1.0, "img_cfg": 1.0},
            },
        })
        return body
    steps = int(options.get("steps") or config.FLUX2_STEPS)
    body.update({
        "strength": _flux2_strength(steps, options),
        "init_image": _encode(image),
        "mask_image": _encode_mask(
            mask if mask is not None else np.full(image.shape[:2], 255, np.uint8)
        ),
        "ref_images": [_encode(image)],
        "ref_image_args": "resize_before_vae=false",
        "sample_params": {
            "scheduler": "flux2",
            "sample_method": "euler",
            "sample_steps": steps,
            "guidance": {"txt_cfg": 1.0},
        },
    })
    return body


def _decode(encoded: str) -> np.ndarray:
    data = np.frombuffer(base64.b64decode(encoded), np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise SdServerError("the model server produced an unreadable image")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def _cancel(client, job_id: str) -> None:
    with contextlib.suppress(Exception):
        client.post(f"/sdcpp/v1/jobs/{job_id}/cancel")


def _report_job_progress(state: dict[str, Any]) -> None:
    """Forward the server's stage/steps to the terminal bar (a no-op in the app)."""
    progress = state.get("progress")
    if not isinstance(progress, dict):
        return
    completed, total = progress.get("completed"), progress.get("total")
    pipeline.report_progress(
        str(progress.get("stage") or ""),
        str(progress.get("detail") or ""),
        completed if isinstance(completed, int) else None,
        total if isinstance(total, int) else None,
        str(progress.get("unit") or "") or None,
    )


def _run_job(session: _Session, body: dict[str, Any], timeout: float) -> np.ndarray:
    deadline = time.monotonic() + timeout
    with _client(session, read=max(60.0, timeout)) as client:
        response = client.post("/sdcpp/v1/img_gen", json=body)
        if response.status_code == 503 and "model_not_loaded" in response.text:
            raise _ModelMissing("the model server has no loaded model")
        if response.status_code != 202:
            raise SdServerError(
                f"the model server rejected the request: HTTP {response.status_code} "
                f"{response.text[:400]}"
            )
        job_id = str(response.json().get("id") or "")
        if not job_id:
            raise SdServerError("the model server returned no job id")
        while True:
            if time.monotonic() > deadline:
                _cancel(client, job_id)
                raise SdServerError(f"generation did not finish within {timeout:.0f}s")
            state = client.get(f"/sdcpp/v1/jobs/{job_id}").json()
            _report_job_progress(state)
            job_status = state.get("status")
            if job_status == "completed":
                images = (state.get("result") or {}).get("images") or []
                if not images or not images[0].get("b64_json"):
                    raise SdServerError("the model server returned no image")
                return _decode(images[0]["b64_json"])
            if job_status in ("failed", "cancelled"):
                error = state.get("error") or {}
                detail = error.get("message") or error.get("code") or "no detail"
                raise SdServerError(f"stable-diffusion.cpp {job_status}: {detail}")
            time.sleep(JOB_POLL)


def _resident(session: _Session) -> str | None:
    """Which served model the server currently holds, without reloading it."""
    if session.loaded is not None:
        return session.loaded
    try:
        with _client(session, read=30.0) as client:
            recipe = (client.get("/sdcpp/v1/models/status").json() or {}).get("recipe")
    except Exception:  # noqa: BLE001 - an unknown state only costs a no-op load
        return None
    session.loaded = next((model for model, name in RECIPES.items() if name == recipe), None)
    return session.loaded


def generate(
    model_id: str, image: np.ndarray, mask: np.ndarray | None, prompt: str,
    options: dict[str, Any],
) -> np.ndarray:
    """Load the model only when it changed, then run one generation."""
    timeout = float(options.get("timeout") or 1800)
    with _inference:
        session = ensure_session()
        if _resident(session) != model_id:
            pipeline.report_progress(f"loading {model_id}")
            _load(session, model_id)
        body = payload(model_id, image, mask, prompt, options)
        try:
            return _run_job(session, body, timeout)
        except _ModelMissing:
            session.loaded = None
            pipeline.report_progress(f"loading {model_id}")
            _load(session, model_id)
            return _run_job(session, body, timeout)


def _atexit() -> None:
    global _session
    session = _session
    if session is not None and session.process is not None:
        _session = None
        _stop(session)


atexit.register(_atexit)
