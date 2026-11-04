"""ComfyUI adapter for the text-removal black box.

The workflow is a Flux Kontext graph. We accept either an API-format graph
(``{"1": {"class_type": ...}}``) or the UI-format export from ComfyUI and
convert it, so edits made in the ComfyUI editor keep working.
"""

from __future__ import annotations

import io
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx
from PIL import Image

from .embed_config import ComfyConfig

# Flux Kontext snaps the input to this set of ~1 MP buckets, which changes the
# aspect ratio. We pad the crop to the nearest bucket so the returned patch
# maps back without distortion.
KONTEXT_BUCKETS: tuple[tuple[int, int], ...] = (
    (672, 1568),
    (688, 1504),
    (720, 1456),
    (752, 1392),
    (800, 1328),
    (832, 1248),
    (880, 1184),
    (944, 1104),
    (1024, 1024),
    (1104, 944),
    (1184, 880),
    (1248, 832),
    (1328, 800),
    (1392, 752),
    (1456, 720),
    (1504, 688),
    (1568, 672),
)

CONTROL_VALUES = {"fixed", "increment", "decrement", "randomize"}
SEED_KEYS = {"seed", "noise_seed"}
SKIP_TYPES = {"Reroute", "Note", "MarkdownNote", "PreviewImage"}
_gpu_lock = threading.Lock()


class ComfyError(RuntimeError):
    pass


@dataclass(frozen=True)
class CropPlan:
    """Padded crop sent to the model plus where the requested box sits inside."""

    x: int
    y: int
    w: int
    h: int
    inner_x: int
    inner_y: int
    inner_w: int
    inner_h: int


def nearest_bucket(w: int, h: int) -> tuple[int, int]:
    if w <= 0 or h <= 0:
        return KONTEXT_BUCKETS[len(KONTEXT_BUCKETS) // 2]
    target = math.log(w / h)
    return min(KONTEXT_BUCKETS, key=lambda bucket: abs(math.log(bucket[0] / bucket[1]) - target))


def plan_crop(
    box: tuple[int, int, int, int],
    page_width: int,
    page_height: int,
    padding: float = 0.08,
) -> CropPlan:
    x, y, w, h = box
    pad = max(24, round(max(w, h) * max(0.0, padding)))
    left = max(0, x - pad)
    top = max(0, y - pad)
    right = min(page_width, x + w + pad)
    bottom = min(page_height, y + h + pad)

    bucket_w, bucket_h = nearest_bucket(w, h)
    target = bucket_w / bucket_h

    current = (right - left) / max(1, bottom - top)
    if current < target:
        needed = round((bottom - top) * target)
        grow = needed - (right - left)
        left = max(0, left - grow // 2)
        right = min(page_width, left + needed)
        left = max(0, right - needed)
    elif current > target:
        needed = round((right - left) / target)
        grow = needed - (bottom - top)
        top = max(0, top - grow // 2)
        bottom = min(page_height, top + needed)
        top = max(0, bottom - needed)

    return CropPlan(
        x=left,
        y=top,
        w=max(1, right - left),
        h=max(1, bottom - top),
        inner_x=x - left,
        inner_y=y - top,
        inner_w=w,
        inner_h=h,
    )


def _link_source(links: dict[int, list], link_id: int) -> list[object]:
    link = links.get(link_id)
    if link is None:
        raise ComfyError(f"workflow references missing link {link_id}")
    return [str(link[1]), link[2]]


def convert_ui_workflow(ui: dict) -> dict:
    """Convert a ComfyUI UI graph to the ``/prompt`` API format."""
    nodes = {node["id"]: node for node in ui.get("nodes") or []}
    links = {link[0]: link for link in ui.get("links") or []}
    api: dict[str, dict] = {}

    for node_id, node in nodes.items():
        class_type = node.get("type")
        if not class_type or class_type in SKIP_TYPES:
            continue
        inputs: dict[str, object] = {}
        for socket in node.get("inputs") or []:
            link_id = socket.get("link")
            if link_id is None:
                continue
            inputs[socket["name"]] = _link_source(links, link_id)

        widgets = node.get("widgets_values")
        if isinstance(widgets, list):
            widget_inputs = [item for item in node.get("inputs") or [] if item.get("widget")]
            index = 0
            for socket in widget_inputs:
                name = socket.get("name") or (socket.get("widget") or {}).get("name")
                if index >= len(widgets):
                    break
                value = widgets[index]
                index += 1
                if name in SEED_KEYS and index < len(widgets) and widgets[index] in CONTROL_VALUES:
                    index += 1
                if socket.get("link") is not None:
                    continue
                if name:
                    inputs[name] = value
        elif isinstance(widgets, dict):
            inputs.update({key: value for key, value in widgets.items() if not isinstance(value, dict)})

        if class_type == "LoadImageOutput":
            class_type = "LoadImage"
            inputs = {key: value for key, value in inputs.items() if key == "image"}
        if class_type == "ImageStitch" and "image2" not in inputs:
            inputs.pop("image2", None)

        api[str(node_id)] = {"class_type": class_type, "inputs": inputs}

    return api


def load_workflow(path: Path) -> dict:
    import json

    if not path.is_file():
        raise ComfyError(f"workflow not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ComfyError(f"cannot read workflow: {exc}") from exc
    if isinstance(raw, dict) and "nodes" in raw:
        return convert_ui_workflow(raw)
    if isinstance(raw, dict) and raw and all(isinstance(v, dict) and "class_type" in v for v in raw.values()):
        return raw
    raise ComfyError("workflow is neither a UI graph nor an API graph")


def _find_nodes(api: dict, class_type: str) -> list[str]:
    return [node_id for node_id, node in api.items() if node.get("class_type") == class_type]


def _resolve_prompt(api: dict, value: object, depth: int = 0) -> str:
    """Follow a conditioning link until the CLIPTextEncode that produced it."""
    while depth < 8:
        if not isinstance(value, list) or not value:
            return ""
        node = api.get(str(value[0]))
        if not isinstance(node, dict):
            return ""
        if node.get("class_type") == "CLIPTextEncode":
            text = (node.get("inputs") or {}).get("text")
            return text if isinstance(text, str) else ""
        inputs = node.get("inputs") or {}
        link = next((inputs[key] for key in ("conditioning", "positive", "negative") if key in inputs), None)
        if link is None:
            return ""
        value = link
        depth += 1
    return ""


def workflow_prompt(api: dict) -> str:
    """The positive prompt a graph would send, used to pre-fill the plugin dialog."""
    for node in api.values():
        if isinstance(node, dict) and node.get("class_type") == "KSampler":
            text = _resolve_prompt(api, (node.get("inputs") or {}).get("positive"))
            if text:
                return text
    for node in api.values():
        if isinstance(node, dict) and node.get("class_type") == "CLIPTextEncode":
            text = (node.get("inputs") or {}).get("text")
            if isinstance(text, str) and text:
                return text
    return ""


class ComfyClient:
    def __init__(self, config: ComfyConfig) -> None:
        self.config = config

    # -------------------------------------------------------------- probe

    def probe(self) -> tuple[bool, str | None, str]:
        try:
            response = httpx.get(f"{self.config.url}/system_stats", timeout=4.0)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return False, None, f"ComfyUI unreachable at {self.config.url}: {exc}"
        try:
            api = load_workflow(self.config.workflow)
        except ComfyError as exc:
            return True, str(exc), "ComfyUI is reachable but the workflow is unusable."
        version = (payload.get("system") or {}).get("comfyui_version", "?")
        return True, None, f"ComfyUI {version} ready with {len(api)} nodes."

    # ------------------------------------------------------------ removal

    def remove_text(
        self,
        image: Image.Image,
        plan: CropPlan,
        *,
        job_id: str,
        check_cancel: Callable[[], None] | None = None,
        prompt: str | None = None,
    ) -> Image.Image:
        """Run the workflow on the planned crop and return the patch for the box."""
        api = load_workflow(self.config.workflow)
        loaders = _find_nodes(api, "LoadImage")
        savers = _find_nodes(api, "SaveImage")
        if not loaders:
            raise ComfyError("workflow has no LoadImage node")
        if not savers:
            raise ComfyError("workflow has no SaveImage node")
        if prompt:
            for node_id in _find_nodes(api, "CLIPTextEncode"):
                api[node_id]["inputs"]["text"] = prompt

        crop = image.crop((plan.x, plan.y, plan.x + plan.w, plan.y + plan.h))
        if crop.mode not in ("RGB", "RGBA"):
            crop = crop.convert("RGB")
        elif crop.mode == "RGBA":
            crop = crop.convert("RGB")
        buffer = io.BytesIO()
        crop.save(buffer, format="PNG")

        upload_name = f"embed-{job_id}.png"
        prefix = f"embed-{job_id}"
        for node_id in loaders:
            api[node_id]["inputs"]["image"] = upload_name
        for node_id in savers:
            api[node_id]["inputs"]["filename_prefix"] = prefix

        prompt_id = ""
        with _gpu_lock:
            with httpx.Client(timeout=httpx.Timeout(60.0, read=60.0)) as client:
                try:
                    upload = client.post(
                        f"{self.config.url}/upload/image",
                        files={"image": (upload_name, buffer.getvalue(), "image/png")},
                        data={"overwrite": "true", "type": "input"},
                    )
                    upload.raise_for_status()
                    stored = upload.json().get("name") or upload_name
                except (httpx.HTTPError, ValueError) as exc:
                    raise ComfyError(f"upload failed: {exc}") from exc
                for node_id in loaders:
                    api[node_id]["inputs"]["image"] = stored

                try:
                    queued = client.post(
                        f"{self.config.url}/prompt",
                        json={"prompt": api, "client_id": f"embed-{job_id}"},
                    )
                except httpx.HTTPError as exc:
                    raise ComfyError(f"queueing failed: {exc}") from exc
                if queued.status_code != 200:
                    raise ComfyError(_describe_error(queued))
                prompt_id = str(queued.json().get("prompt_id") or "")
                if not prompt_id:
                    raise ComfyError("ComfyUI did not return a prompt id")

                deadline = time.time() + self.config.timeout
                output = None
                try:
                    while time.time() < deadline:
                        if check_cancel is not None:
                            check_cancel()
                        time.sleep(1.0)
                        try:
                            history = client.get(f"{self.config.url}/history/{prompt_id}").json()
                        except (httpx.HTTPError, ValueError):
                            continue
                        entry = history.get(prompt_id) if isinstance(history, dict) else None
                        if not entry:
                            continue
                        status = entry.get("status") or {}
                        if status.get("status_str") == "error":
                            raise ComfyError(_status_error(status))
                        if status.get("completed"):
                            output = _pick_output(entry.get("outputs") or {}, savers)
                            break
                except BaseException:
                    self.cancel(prompt_id)
                    raise
                if output is None:
                    self.cancel(prompt_id)
                    raise ComfyError("ComfyUI did not finish in time")

                try:
                    fetched = client.get(f"{self.config.url}/view", params=output)
                    fetched.raise_for_status()
                except httpx.HTTPError as exc:
                    raise ComfyError(f"cannot read the generated image: {exc}") from exc

        result = Image.open(io.BytesIO(fetched.content)).convert("RGB")
        if result.size != (plan.w, plan.h):
            result = result.resize((plan.w, plan.h), Image.Resampling.LANCZOS)
        patch = result.crop(
            (
                plan.inner_x,
                plan.inner_y,
                plan.inner_x + plan.inner_w,
                plan.inner_y + plan.inner_h,
            )
        )
        return patch

    def cancel(self, prompt_id: str) -> None:
        try:
            httpx.post(f"{self.config.url}/queue", json={"delete": [prompt_id]}, timeout=5.0)
        except httpx.HTTPError:
            pass


def _pick_output(outputs: dict, savers: list[str]) -> dict | None:
    ordered = [outputs[node_id] for node_id in savers if node_id in outputs]
    ordered.extend(value for key, value in outputs.items() if key not in savers)
    for output in ordered:
        for image in output.get("images") or []:
            if image.get("type") == "temp":
                continue
            return image
    return None


def _describe_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"ComfyUI rejected the prompt ({response.status_code})"
    nodes = payload.get("node_errors") or {}
    details = []
    for node_id, error in nodes.items():
        messages = error.get("errors") if isinstance(error, dict) else None
        if messages:
            details.append(f"node {node_id}: " + "; ".join(str(item.get("message")) for item in messages))
    if details:
        return "ComfyUI rejected the prompt: " + " | ".join(details)
    if isinstance(payload.get("error"), dict):
        return f"ComfyUI rejected the prompt: {payload['error'].get('message')}"
    return f"ComfyUI rejected the prompt ({response.status_code})"


def _status_error(status: dict) -> str:
    for message in status.get("messages") or []:
        if isinstance(message, list) and len(message) == 2 and message[0] == "execution_error":
            detail = message[1] if isinstance(message[1], dict) else {}
            return str(detail.get("exception_message") or "execution failed")
    return "execution failed"
