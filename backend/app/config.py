"""Private, repository-local application configuration shared by all entry points."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config.json"

NonEmptyString = Annotated[str, Field(min_length=1, pattern=r"\S")]
Port = Annotated[int, Field(ge=1, le=65535)]


class ConfigError(RuntimeError):
    pass


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class ServerConfig(_Section):
    port: Port = 8030
    devPort: Port = 5173


class LocalModelsConfig(_Section):
    directory: NonEmptyString = ".models"
    device: Literal["auto", "cuda", "cpu"] = "auto"


class VisionConfig(_Section):
    detectionMaxSide: int = Field(default=1600, ge=512, le=4096)


class ImageConfig(_Section):
    maxSide: int = Field(default=1920, ge=256, le=8192)
    quality: int = Field(default=80, ge=40, le=95)


class ImageOverride(_Section):
    maxSide: int | None = Field(default=None, ge=256, le=8192)
    quality: int | None = Field(default=None, ge=40, le=95)


class WebSearchConfig(_Section):
    """Opt-in native web-search tool for a profile's translation requests.

    The tool object is sent verbatim in ``tools``. Providers implement it
    differently (``web_search``, ``web_search_preview``, ``builtin_function``…),
    so it is a free-form object rather than an enum.
    """

    enabled: bool = True
    tool: dict[str, object] = Field(default_factory=lambda: {"type": "web_search"})
    instruction: NonEmptyString | None = None
    maxUses: int | None = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def validate_tool(self) -> WebSearchConfig:
        kind = self.tool.get("type")
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError("webSearch.tool needs a non-empty string type")
        return self


class ModelProfile(_Section):
    model: NonEmptyString
    endpoint: NonEmptyString = Field(repr=False)
    api_key: SecretStr = Field(min_length=1)
    image: ImageOverride | None = None
    webSearch: WebSearchConfig | None = None
    additional_parameters: dict[str, object] = Field(default_factory=dict, repr=False)

    @model_validator(mode="after")
    def validate_key(self) -> ModelProfile:
        if not self.api_key.get_secret_value().strip():
            raise ValueError("api_key must not be blank")
        return self


class LLMConfig(_Section):
    defaultProfile: NonEmptyString | None = None
    image: ImageConfig = Field(default_factory=ImageConfig)
    profiles: dict[NonEmptyString, ModelProfile] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_default(self) -> LLMConfig:
        if self.defaultProfile is not None and self.defaultProfile not in self.profiles:
            raise ValueError("defaultProfile must name a configured profile")
        return self

    @property
    def default_profile(self) -> str | None:
        return self.defaultProfile or next(iter(self.profiles), None)


class InpaintConfig(_Section):
    sdCli: NonEmptyString | None = None


class AppConfig(_Section):
    version: int = Field(default=1, ge=1, le=1)
    server: ServerConfig = Field(default_factory=ServerConfig)
    localModels: LocalModelsConfig = Field(default_factory=LocalModelsConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    inpaint: InpaintConfig = Field(default_factory=InpaintConfig)


def load_config() -> AppConfig:
    try:
        text = CONFIG_PATH.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return AppConfig()
    except UnicodeError:
        raise ConfigError("config.json is not valid UTF-8 JSON") from None
    except OSError:
        raise ConfigError("config.json could not be read") from None
    try:
        data = json.loads(text)
    except (ValueError, UnicodeError):
        raise ConfigError("config.json is not valid UTF-8 JSON") from None
    try:
        return AppConfig.model_validate(data)
    except ValidationError as exc:
        # Never include input values: a validation error may contain a whole profile.
        fields = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'root'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_context=False, include_url=False)
        )
        raise ConfigError(f"Invalid config.json: {fields}") from None


def resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    return (CONFIG_PATH.parent / path).resolve() if not path.is_absolute() else path.resolve()


def model_dir() -> Path:
    return resolve_path(load_config().localModels.directory)


def device() -> str:
    """Prefer CUDA when available, while allowing local models to force CPU."""
    if load_config().localModels.device == "cpu":
        return "cpu"
    try:
        import torch
    except Exception:  # noqa: BLE001 - torch is optional
        return "cpu"
    try:
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001 - broken optional CUDA installs must fall back
        return "cpu"


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate config.json or print public server defaults")
    parser.add_argument("--server", action="store_true", help="print only non-secret server defaults")
    args = parser.parse_args()
    try:
        config = load_config()
    except ConfigError as exc:
        parser.exit(1, f"{exc}\n")
    if args.server:
        print(config.server.model_dump_json())
    else:
        print("config.json is valid" if CONFIG_PATH.exists() else "Using built-in configuration defaults")


if __name__ == "__main__":
    main()
