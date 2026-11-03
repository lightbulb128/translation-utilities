"""OpenAI Responses API-compatible client and test fake."""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
MODELS_PATH = ROOT / "models.json"
ENV_PATH = ROOT / ".env"
load_dotenv(ENV_PATH)

VISION_MAX_SIDE_ENV = "VISION_MAX_SIDE"
VISION_QUALITY_ENV = "VISION_JPEG_QUALITY"
IMAGE_MAX_SIDE_RANGE = (256, 8192)
IMAGE_QUALITY_RANGE = (40, 95)


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise RuntimeError(f"{name} must be an integer, got {raw!r}") from None
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


DEFAULT_IMAGE_MAX_SIDE = _env_int(VISION_MAX_SIDE_ENV, 1920, *IMAGE_MAX_SIDE_RANGE)
DEFAULT_IMAGE_QUALITY = _env_int(VISION_QUALITY_ENV, 80, *IMAGE_QUALITY_RANGE)


@dataclass(frozen=True)
class ImageInputConfig:
    """JPEG proxy settings for vision requests (long edge cap and quality)."""

    max_side: int = DEFAULT_IMAGE_MAX_SIDE
    quality: int = DEFAULT_IMAGE_QUALITY


def default_image_config() -> ImageInputConfig:
    """The ``.env`` defaults, used when a model profile has no ``image`` block."""
    return ImageInputConfig(DEFAULT_IMAGE_MAX_SIDE, DEFAULT_IMAGE_QUALITY)


@dataclass(frozen=True)
class LLMConfig:
    endpoint: str
    api_key: str = field(repr=False)
    model: str
    model_id: str = ""
    image: ImageInputConfig = field(default_factory=default_image_config)
    additional: dict[str, object] = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        return bool(self.endpoint.strip() and self.api_key.strip() and self.model.strip())

    @property
    def responses_url(self) -> str:
        endpoint = self.endpoint.strip().rstrip("/")
        return endpoint if endpoint.endswith("/responses") else f"{endpoint}/responses"


@dataclass(frozen=True)
class LLMReply:
    text: str
    input_tokens: int
    output_tokens: int
    raw: dict


ProgressCallback = Callable[[dict], None]


class Provider(Protocol):
    model: str

    def respond(
        self,
        content: list[dict],
        schema: dict | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> LLMReply: ...


@dataclass(frozen=True)
class ModelOption:
    id: str
    model: str


@dataclass(frozen=True)
class _ModelEntry:
    endpoint: str
    api_key: str = field(repr=False)
    model: str
    image: ImageInputConfig = field(default_factory=default_image_config)
    additional: dict[str, object] = field(default_factory=dict)


def available_models() -> list[ModelOption]:
    models = _read_models()
    return [ModelOption(id=model_id, model=entry.model) for model_id, entry in models.items()]


def load_config(model_id: str | None = None) -> LLMConfig:
    models = _read_models()
    selected_id = model_id if model_id is not None else next(iter(models))
    entry = models.get(selected_id)
    if entry is None:
        raise RuntimeError("Selected model is not defined in models.json")
    return LLMConfig(
        endpoint=entry.endpoint,
        api_key=entry.api_key,
        model=entry.model,
        model_id=selected_id,
        image=entry.image,
        additional=entry.additional,
    )


def _image_config(value: object, model_id: str) -> ImageInputConfig:
    defaults = default_image_config()
    if value is None:
        return defaults
    if not isinstance(value, dict):
        raise RuntimeError(f"models.json profile {model_id!r}: image must be an object")
    max_side = value.get("maxSide", defaults.max_side)
    quality = value.get("quality", defaults.quality)
    low, high = IMAGE_MAX_SIDE_RANGE
    if not isinstance(max_side, int) or isinstance(max_side, bool) or not low <= max_side <= high:
        raise RuntimeError(
            f"models.json profile {model_id!r}: image.maxSide must be an integer between {low} and {high}"
        )
    low, high = IMAGE_QUALITY_RANGE
    if not isinstance(quality, int) or isinstance(quality, bool) or not low <= quality <= high:
        raise RuntimeError(
            f"models.json profile {model_id!r}: image.quality must be an integer between {low} and {high}"
        )
    return ImageInputConfig(max_side=max_side, quality=quality)


def _read_models() -> dict[str, _ModelEntry]:
    try:
        data = json.loads(MODELS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError("models.json was not found in the repository root") from exc
    except OSError as exc:
        raise RuntimeError("models.json could not be read") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("models.json is not valid JSON") from exc
    if not isinstance(data, dict) or not data:
        raise RuntimeError("models.json must contain a non-empty object of model configurations")

    models: dict[str, _ModelEntry] = {}
    for model_id, values in data.items():
        if not isinstance(model_id, str) or not model_id.strip() or not isinstance(values, dict):
            raise RuntimeError("models.json contains an invalid model configuration")
        model_values = {key: values.get(key) for key in ("model", "endpoint", "api_key")}
        if any(not isinstance(value, str) or not value.strip() for value in model_values.values()):
            raise RuntimeError("Each models.json entry must define non-empty model, endpoint, and api_key strings")
        models[model_id] = _ModelEntry(
            endpoint=model_values["endpoint"],
            api_key=model_values["api_key"],
            model=model_values["model"],
            image=_image_config(values.get("image"), model_id),
            additional=_additional_parameters(values.get("additional_parameters"), model_id),
        )
    return models


def _additional_parameters(value: object, model_id: str) -> dict[str, object]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise RuntimeError(f"models.json profile {model_id!r}: additional_parameters must be an object")
    if any(not isinstance(key, str) for key in value):
        raise RuntimeError(
            f"models.json profile {model_id!r}: additional_parameters keys must be strings"
        )
    return dict(value)


def image_data_url(image: bytes, media_type: str = "image/jpeg") -> str:
    encoded = base64.b64encode(image).decode("ascii")
    return f"data:{media_type};base64,{encoded}"


class ResponsesProvider:
    def __init__(
        self,
        config: LLMConfig | None = None,
        transport: httpx.BaseTransport | None = None,
        model_id: str | None = None,
        timeout: float = 180.0,
        attempts: int = 3,
    ) -> None:
        self.config = config or load_config(model_id)
        self.model = self.config.model
        self.transport = transport
        self.timeout = timeout
        self.attempts = max(1, attempts)
        if not self.config.configured:
            raise RuntimeError("Selected model configuration is incomplete in models.json")
        _validate_endpoint(self.config.endpoint)

    def respond(
        self,
        content: list[dict],
        schema: dict | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> LLMReply:
        payload: dict = dict(self.config.additional)
        payload["model"] = self.config.model
        payload["input"] = [{"role": "user", "content": _content_with_schema(content, schema)}]
        if schema is not None:
            text_options = payload.get("text")
            text_options = dict(text_options) if isinstance(text_options, dict) else {}
            text_options["format"] = {
                "type": "json_schema",
                "name": schema["name"],
                "strict": True,
                "schema": schema["schema"],
            }
            payload["text"] = text_options
        if payload.get("stream") is False:
            return self._respond_buffered(payload)
        try:
            return self._respond_stream(payload, on_progress)
        except _StreamUnsupported:
            return self._respond_buffered(payload)

    def _respond_buffered(self, payload: dict) -> LLMReply:
        payload = {key: value for key, value in payload.items() if key != "stream"}
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        for attempt in range(self.attempts):
            try:
                with httpx.Client(
                    transport=self.transport,
                    timeout=httpx.Timeout(self.timeout, connect=min(15.0, self.timeout)),
                    follow_redirects=False,
                ) as client:
                    response = client.post(self.config.responses_url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                if attempt == self.attempts - 1:
                    raise RuntimeError(f"Responses API request failed ({type(exc).__name__})") from exc
                time.sleep(2**attempt)
                continue

            if response.status_code == 429 or response.status_code >= 500:
                if attempt == self.attempts - 1:
                    raise RuntimeError(f"Responses API returned HTTP {response.status_code} after retries")
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = min(8.0, max(0.0, float(retry_after))) if retry_after else 2**attempt
                except ValueError:
                    delay = 2**attempt
                time.sleep(delay)
                continue
            if response.is_error:
                raise RuntimeError(f"Responses API returned HTTP {response.status_code}")

            return self._reply_from_raw(_response_json(response))
        raise RuntimeError("Responses API request failed after retries")

    def _respond_stream(self, payload: dict, on_progress: ProgressCallback | None) -> LLMReply:
        """Read SSE events, reporting generated text and whether <result> arrived."""
        stream_payload = {**payload, "stream": True}
        headers = {"Authorization": f"Bearer {self.config.api_key}", "Content-Type": "application/json"}
        started = time.perf_counter()
        last_report = 0.0

        def report(chars: int, saw_result: bool, force: bool = False) -> None:
            nonlocal last_report
            if on_progress is None:
                return
            now = time.perf_counter()
            if not force and now - last_report < 0.2:
                return
            last_report = now
            try:
                on_progress(
                    {
                        "chars": chars,
                        "tokens": chars // 4,
                        "result": saw_result,
                        "seconds": round(now - started, 1),
                    }
                )
            except Exception:  # noqa: BLE001 - progress must never break the request
                pass

        for attempt in range(self.attempts):
            text_parts: list[str] = []
            total_chars = 0
            saw_result = False
            window = ""
            raw: dict | None = None
            try:
                with self._client() as client:
                    with client.stream(
                        "POST",
                        self.config.responses_url,
                        headers=headers,
                        json=stream_payload,
                    ) as response:
                        if response.status_code in {400, 422}:
                            response.read()
                            raise _StreamUnsupported()
                        if response.status_code == 429 or response.status_code >= 500:
                            response.read()
                            if attempt == self.attempts - 1:
                                raise RuntimeError(
                                    f"Responses API returned HTTP {response.status_code} after retries"
                                )
                            retry_after = response.headers.get("Retry-After")
                            try:
                                delay = min(8.0, max(0.0, float(retry_after))) if retry_after else 2**attempt
                            except ValueError:
                                delay = 2**attempt
                            time.sleep(delay)
                            continue
                        if response.is_error:
                            response.read()
                            raise RuntimeError(f"Responses API returned HTTP {response.status_code}")

                        content_type = response.headers.get("content-type", "")
                        if "text/event-stream" not in content_type:
                            response.read()
                            return self._reply_from_raw(_response_json(response))

                        event_name = ""
                        for line in response.iter_lines():
                            if not line or line.startswith(":"):
                                continue
                            if line.startswith("event:"):
                                event_name = line[6:].strip()
                                continue
                            if line.startswith("data:"):
                                data = line[5:].strip()
                                if not data or data == "[DONE]":
                                    continue
                                try:
                                    event = json.loads(data)
                                except json.JSONDecodeError:
                                    continue
                                if not isinstance(event, dict):
                                    continue
                                kind = event.get("type") or event_name
                                piece = event.get("delta")
                                if kind == "response.output_text.delta":
                                    if not isinstance(piece, str):
                                        continue
                                    text_parts.append(piece)
                                    total_chars += len(piece)
                                    window = (window + piece)[-64:]
                                    if "<result>" in window.lower():
                                        saw_result = True
                                    report(total_chars, saw_result)
                                elif kind == "response.output_text.done":
                                    final_piece = event.get("text")
                                    if not isinstance(final_piece, str):
                                        continue
                                    text_parts = [final_piece]
                                    total_chars = max(total_chars, len(final_piece))
                                    if "<result>" in final_piece.lower():
                                        saw_result = True
                                    report(total_chars, saw_result, force=True)
                                elif kind in {
                                    "response.reasoning_text.delta",
                                    "response.reasoning_summary_text.delta",
                                }:
                                    if isinstance(piece, str):
                                        total_chars += len(piece)
                                        report(total_chars, saw_result)
                                elif kind == "response.completed":
                                    candidate = event.get("response")
                                    if isinstance(candidate, dict):
                                        raw = candidate
                                    elif event.get("object") == "response":
                                        raw = event
                                elif kind in {"error", "response.failed"}:
                                    failure = event.get("error") or event.get("message") or "streaming error"
                                    raise RuntimeError(f"Responses API stream failed: {failure}")
                                elif isinstance(event.get("choices"), list):
                                    for choice in event["choices"]:
                                        content_delta = (choice or {}).get("delta") or {}
                                        piece = content_delta.get("content")
                                        if isinstance(piece, str):
                                            text_parts.append(piece)
                                            total_chars += len(piece)
                                            window = (window + piece)[-64:]
                                            if "<result>" in window.lower():
                                                saw_result = True
                                            report(total_chars, saw_result)

                report(total_chars, saw_result, force=True)
                text = "".join(text_parts)
                if raw is not None:
                    try:
                        text = _response_text(raw) or text
                    except RuntimeError:
                        pass
                if not text:
                    raise RuntimeError("Responses API response contains no output text")
                return LLMReply(
                    text=text,
                    input_tokens=_usage_tokens(raw or {}, "input_tokens"),
                    output_tokens=_usage_tokens(raw or {}, "output_tokens"),
                    raw=raw or {},
                )
            except httpx.HTTPError as exc:
                if attempt == self.attempts - 1:
                    raise RuntimeError(f"Responses API request failed ({type(exc).__name__})") from exc
                time.sleep(2**attempt)
                continue
        raise RuntimeError("Responses API request failed after retries")

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self.transport,
            timeout=httpx.Timeout(self.timeout, connect=min(15.0, self.timeout)),
            follow_redirects=False,
        )

    def _reply_from_raw(self, raw: object) -> LLMReply:
        if not isinstance(raw, dict):
            raise RuntimeError("Responses API returned an invalid response object")
        return LLMReply(
            text=_response_text(raw),
            input_tokens=_usage_tokens(raw, "input_tokens"),
            output_tokens=_usage_tokens(raw, "output_tokens"),
            raw=raw,
        )


class _StreamUnsupported(Exception):
    """The endpoint rejected `stream: true`; retry without it."""


def _response_json(response: httpx.Response) -> object:
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError("Responses API returned invalid JSON") from exc


class FakeProvider:
    """Deterministic fake for tests; each response is returned in call order."""

    def __init__(self, responses: list[LLMReply], model: str = "fake-model") -> None:
        self.responses = list(responses)
        self.model = model
        self.calls: list[tuple[list[dict], dict | None]] = []

    def respond(
        self,
        content: list[dict],
        schema: dict | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> LLMReply:
        self.calls.append((content, schema))
        if not self.responses:
            raise RuntimeError("fake provider has no queued responses")
        return self.responses.pop(0)


def _validate_endpoint(endpoint: str) -> None:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise RuntimeError("Configured model endpoint must be an HTTP(S) URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RuntimeError("Configured model endpoint must not contain credentials, query parameters, or a fragment")
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and parsed.hostname.lower() not in local_hosts:
        raise RuntimeError("Configured model endpoint must use HTTPS except for a loopback service")


def _content_with_schema(content: list[dict], schema: dict | None) -> list[dict]:
    """Append the result-tag instruction, an example and the JSON schema.

    ``text.format`` is advisory on OpenAI-compatible endpoints; some providers
    (DeepSeek, MiniMax) ignore it or wrap the JSON in prose/fences. Asking for a
    ``<result>`` block lets the model reason freely while the parser only consumes
    the tagged object, and repeating the schema in the prompt — which every
    provider reads — keeps the shape predictable.
    """
    updated = [dict(block) for block in content]
    if schema is None:
        return updated
    note = (
        "\n\nPut the answer in a <result></result> block and write nothing else inside the "
        "block. Text outside the block is ignored, so you may reason freely before it."
    )
    example = schema.get("example")
    if example is not None:
        note += "\nExample:\n<result>\n" + json.dumps(example, ensure_ascii=False) + "\n</result>"
    note += "\nFollow this JSON schema exactly:\n" + json.dumps(
        schema["schema"], ensure_ascii=False, separators=(",", ":")
    )
    for block in reversed(updated):
        if block.get("type") == "input_text" and isinstance(block.get("text"), str):
            block["text"] += note
            return updated
    updated.append({"type": "input_text", "text": note.strip()})
    return updated


def _response_text(raw: dict) -> str:
    direct = raw.get("output_text")
    if isinstance(direct, str) and direct:
        return direct
    parts: list[str] = []
    output = raw.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            if item.get("type") not in (None, "message"):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if isinstance(block, dict) and block.get("type") in {"output_text", "text"}:
                    text = block.get("text")
                    if isinstance(text, str):
                        parts.append(text)
    if not parts:
        raise RuntimeError("Responses API response contains no output text")
    return "\n".join(parts)


def _usage_tokens(raw: dict, key: str) -> int:
    usage = raw.get("usage")
    value = usage.get(key) if isinstance(usage, dict) else 0
    return value if isinstance(value, int) and value >= 0 else 0
