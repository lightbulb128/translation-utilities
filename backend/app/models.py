from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

DETECT_PROMPT_VERSION = "detect.3"
TRANSLATE_PROMPT_VERSION = "translate.1"
OCR_PROMPT_VERSION = "ocr.3"


class Crop(BaseModel):
    x: int
    y: int
    w: int
    h: int


class PageTransform(BaseModel):
    angle: float = 0.0
    crop: Crop
    scaleX: float = 1.0
    scaleY: float = 1.0
    status: Literal["raw", "generated", "adjusted", "reviewed"] = "raw"
    warning: Optional[str] = None


class PageInfo(BaseModel):
    id: str
    name: str
    width: int
    height: int
    dpi: Optional[float] = None
    mode: str = "L"
    transform: PageTransform


class Settings(BaseModel):
    scanDir: str = "scan"
    outDir: str = "cut"


class WorkspaceInfo(BaseModel):
    root: str
    scanDir: str
    outDir: str
    pages: list[PageInfo]
    settings: Settings


class SizeSpec(BaseModel):
    w: int = Field(gt=0)
    h: int = Field(gt=0)


class GenerateRequest(BaseModel):
    scope: Literal["all", "page"] = "all"
    pageIds: list[str] = Field(default_factory=list)
    sizePolicy: Literal["individual", "interior", "uniform"] = "individual"
    sizeMode: Literal["any", "previous", "next", "custom"] = "any"
    customSize: Optional[SizeSpec] = None


class ExportRequest(BaseModel):
    pageIds: list[str] = Field(default_factory=list)
    overwrite: bool = False


class UpdatePagesRequest(BaseModel):
    pages: dict[str, PageTransform]


class OpenRequest(BaseModel):
    path: str


class TranslateBox(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)


class TranslateBubble(BaseModel):
    id: str
    box: TranslateBox
    kind: Literal["inside_bubble", "outside_bubble"] = "inside_bubble"
    direction: Literal["vertical", "horizontal", "unknown"] = "unknown"
    speaker: str = ""
    order: int = Field(ge=0)
    text: str = ""
    translation: str = ""
    translationLocked: bool = True
    origin: Literal["human", "ai"] = "human"
    edited: bool = False

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_kind(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        migrated = dict(value)
        kind = migrated.get("kind")
        if not isinstance(kind, str):
            return migrated
        normalized = kind.strip().lower()
        if normalized in {"speech", "thought", "inside bubble", "inside_bubble"}:
            migrated["kind"] = "inside_bubble"
        elif normalized in {"narration", "sfx", "sign", "other", "outside bubble", "outside_bubble"}:
            migrated["kind"] = "outside_bubble"
        else:
            return migrated
        if not migrated.get("speaker"):
            role_labels = {"narration": "Narrator", "sfx": "SFX", "sign": "Sign"}
            if normalized in role_labels:
                migrated["speaker"] = role_labels[normalized]
        return migrated


class TranslatePageDoc(BaseModel):
    version: Literal[1] = 1
    pageId: str
    sourceFile: str
    sourceVersion: str = ""
    summary: str = ""
    summaryEdited: bool = False
    bubbles: list[TranslateBubble] = Field(default_factory=list)
    detected: bool = False
    detectionModel: Optional[str] = None
    translationModel: Optional[str] = None
    detectionPromptVersion: Optional[str] = None
    translationPromptVersion: Optional[str] = None
    ocrModel: Optional[str] = None
    ocrPromptVersion: Optional[str] = None
    inputTokens: int = 0
    outputTokens: int = 0
    lastError: Optional[str] = None


class TranslateWorkContext(BaseModel):
    summary: str = ""
    inputTokens: int = 0
    outputTokens: int = 0


class UpdateTranslateWorkContext(BaseModel):
    summary: str = ""


class TranslatePageInfo(BaseModel):
    id: str
    name: str
    width: int
    height: int
    dpi: Optional[float] = None
    mode: str = "L"
    sourceVersion: str
    hasDocument: bool = False
    bubbleCount: int = 0
    detected: bool = False
    translatedCount: int = 0
    staleSource: bool = False
    staleDetection: bool = False
    staleTranslation: bool = False
    lastError: Optional[str] = None


class TranslateWorkspaceInfo(BaseModel):
    root: str
    inputDir: str
    outputDir: str
    workContext: TranslateWorkContext
    pages: list[TranslatePageInfo]


class TranslateDetectRequest(BaseModel):
    pageIds: list[str] = Field(min_length=1)
    modelId: str = Field(min_length=1)


class TranslateRequest(BaseModel):
    pageIds: list[str] = Field(min_length=1)
    contextPages: int = Field(default=3, ge=0, le=50)
    modelId: str = Field(min_length=1)


class LLMModelOption(BaseModel):
    id: str
    model: str


class LLMStatus(BaseModel):
    configured: bool
    models: list[LLMModelOption] = Field(default_factory=list)
    defaultModelId: Optional[str] = None


class LLMTestRequest(BaseModel):
    modelId: str = Field(min_length=1)


class LabelPlusExportRequest(BaseModel):
    overwrite: bool = False


class BubbleOCRRequest(BaseModel):
    bubbleId: str
    modelId: str = Field(min_length=1)
