from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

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
    skipAnnotated: bool = False


class TranslateRequest(BaseModel):
    pageIds: list[str] = Field(min_length=1)
    contextPages: int = Field(default=3, ge=0, le=50)
    modelId: str = Field(min_length=1)
    skipTranslated: bool = False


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


# --------------------------------------------------------------------- embed


class EmbedBox(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)


class EmbedRasterLayer(BaseModel):
    """A pixel layer placed in source-image coordinates.

    ``image`` and ``mask`` are file names inside ``embed/layers/<pageId>/``.
    The mask is white where the layer is painted and black where the user
    erased it, which maps onto a PSD layer mask without extra work.
    """

    kind: Literal["raster"] = "raster"
    id: str
    name: str = ""
    visible: bool = True
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    x: int
    y: int
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    image: str
    mask: Optional[str] = None
    bubbleId: Optional[str] = None


class EmbedTextLayer(BaseModel):
    """Vertical text. The block grows leftwards from ``x + w`` as columns fill.

    ``x``/``y`` are the top-left corner of the laid-out block; ``w``/``h`` are
    recomputed by the renderer and sent back for the editor's selection box.
    """

    kind: Literal["text"] = "text"
    id: str
    name: str = ""
    visible: bool = True
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    x: int
    y: int
    w: int = Field(default=1, ge=0)
    h: int = Field(default=1, ge=0)
    text: str = ""
    fontSize: float = Field(default=48.0, gt=0)
    lineHeight: float = Field(default=1.05, gt=0)
    columnGap: float = Field(default=0.15, ge=0)
    color: str = "#000000"
    bubbleId: Optional[str] = None

    @model_validator(mode="after")
    def normalize_color(self) -> "EmbedTextLayer":
        value = self.color.strip()
        if not value.startswith("#"):
            value = f"#{value}"
        if len(value) == 4:
            value = "#" + "".join(char * 2 for char in value[1:])
        if len(value) != 7:
            raise ValueError(f"invalid color: {self.color}")
        int(value[1:], 16)
        self.color = value.lower()
        return self


EmbedLayer = Annotated[
    Union[EmbedRasterLayer, EmbedTextLayer],
    Field(discriminator="kind"),
]


class EmbedPageDoc(BaseModel):
    version: Literal[1] = 1
    pageId: str
    sourceFile: str
    sourceVersion: str = ""
    layers: list[EmbedLayer] = Field(default_factory=list)


class EmbedPageInfo(BaseModel):
    id: str
    name: str
    width: int
    height: int
    dpi: Optional[float] = None
    mode: str = "L"
    sourceVersion: str
    hasDocument: bool = False
    layerCount: int = 0
    textCount: int = 0
    patchCount: int = 0
    translatedCount: int = 0
    staleSource: bool = False
    lastError: Optional[str] = None


class EmbedWorkspaceInfo(BaseModel):
    root: str
    inputDir: str
    outputDir: str
    pages: list[EmbedPageInfo]


class EmbedRemoveRequest(BaseModel):
    regions: list[EmbedBox] = Field(min_length=1, max_length=32)
    prompt: Optional[str] = None


class EmbedSyncRequest(BaseModel):
    """Create text layers for translated bubbles that have none yet."""


class EmbedExportRequest(BaseModel):
    pageIds: list[str] = Field(default_factory=list)
    format: Literal["psd", "png"] = "psd"
    overwrite: bool = False


class EmbedExportStatus(BaseModel):
    dir: str
    total: int
    existing: int
    samples: list[str] = Field(default_factory=list)


class EmbedServiceStatus(BaseModel):
    comfyReachable: bool
    workflow: Optional[str] = None
    workflowError: Optional[str] = None
    fontReady: bool
    fontName: str
    message: str = ""
