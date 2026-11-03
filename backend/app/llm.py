"""OpenAI Responses API-compatible client and test fake."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import httpx

MODELS_PATH = Path(__file__).resolve().parents[2] / "models.json"


@dataclass(frozen=True)
class LLMConfig:
    endpoint: str
    api_key: str = field(repr=False)
    model: str
    model_id: str = ""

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


class Provider(Protocol):
    model: str

    def respond(self, content: list[dict], schema: dict | None = None) -> LLMReply: ...


@dataclass(frozen=True)
class ModelOption:
    id: str
    model: str


def available_models() -> list[ModelOption]:
    models = _read_models()
    return [ModelOption(id=model_id, model=values["model"]) for model_id, values in models.items()]


def load_config(model_id: str | None = None) -> LLMConfig:
    models = _read_models()
    selected_id = model_id if model_id is not None else next(iter(models))
    values = models.get(selected_id)
    if values is None:
        raise RuntimeError("Selected model is not defined in models.json")
    return LLMConfig(
        endpoint=values["endpoint"],
        api_key=values["api_key"],
        model=values["model"],
        model_id=selected_id,
    )


def _read_models() -> dict[str, dict[str, str]]:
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

    models: dict[str, dict[str, str]] = {}
    for model_id, values in data.items():
        if not isinstance(model_id, str) or not model_id.strip() or not isinstance(values, dict):
            raise RuntimeError("models.json contains an invalid model configuration")
        model_values = {key: values.get(key) for key in ("model", "endpoint", "api_key")}
        if any(not isinstance(value, str) or not value.strip() for value in model_values.values()):
            raise RuntimeError("Each models.json entry must define non-empty model, endpoint, and api_key strings")
        models[model_id] = model_values
    return models


def image_data_url(image: bytes, media_type: str = "image/jpeg") -> str:
    encoded = base64.b64encode(image).decode("ascii")
    return f"data:{media_type};base64,{encoded}"


class ResponsesProvider:
    def __init__(
        self,
        config: LLMConfig | None = None,
        transport: httpx.BaseTransport | None = None,
        model_id: str | None = None,
    ) -> None:
        self.config = config or load_config(model_id)
        self.model = self.config.model
        self.transport = transport
        if not self.config.configured:
            raise RuntimeError("Selected model configuration is incomplete in models.json")
        _validate_endpoint(self.config.endpoint)

    def respond(self, content: list[dict], schema: dict | None = None) -> LLMReply:
        payload: dict = {
            "model": self.config.model,
            "input": [{"role": "user", "content": content}],
        }
        if schema is not None:
            payload["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": schema["name"],
                    "strict": True,
                    "schema": schema["schema"],
                }
            }

        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        for attempt in range(3):
            try:
                with httpx.Client(
                    transport=self.transport,
                    timeout=httpx.Timeout(180.0, connect=15.0),
                    follow_redirects=False,
                ) as client:
                    response = client.post(self.config.responses_url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                if attempt == 2:
                    raise RuntimeError(f"Responses API request failed ({type(exc).__name__})") from exc
                time.sleep(2**attempt)
                continue

            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 2:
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

            try:
                raw = response.json()
            except ValueError as exc:
                raise RuntimeError("Responses API returned invalid JSON") from exc
            if not isinstance(raw, dict):
                raise RuntimeError("Responses API returned an invalid response object")
            return LLMReply(
                text=_response_text(raw),
                input_tokens=_usage_tokens(raw, "input_tokens"),
                output_tokens=_usage_tokens(raw, "output_tokens"),
                raw=raw,
            )
        raise RuntimeError("Responses API request failed after retries")


class FakeProvider:
    """Deterministic fake for tests; each response is returned in call order."""

    def __init__(self, responses: list[LLMReply], model: str = "fake-model") -> None:
        self.responses = list(responses)
        self.model = model
        self.calls: list[tuple[list[dict], dict | None]] = []

    def respond(self, content: list[dict], schema: dict | None = None) -> LLMReply:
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
