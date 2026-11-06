from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

DETECT_PROMPT_VERSION = "detect.4"
TRANSLATE_PROMPT_VERSION = "translate.2"
OCR_PROMPT_VERSION = "ocr.4"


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


# ------------------------------------------------------------------ organize


class OrganizeFolderInfo(BaseModel):
    path: str
    exists: bool
    count: int = 0


class OrganizeInfo(BaseModel):
    root: str
    finalDir: str
    original: OrganizeFolderInfo
    compressed: OrganizeFolderInfo
    censored: OrganizeFolderInfo
    merged: OrganizeFolderInfo


class OrganizeGrayImage(BaseModel):
    name: str
    mode: str
    width: int
    height: int
    grayRatio: float


class OrganizeGrayScan(BaseModel):
    dir: str
    total: int
    ratio: float = 0.95
    sample: int = 1
    threshold: int = 10
    candidates: list[OrganizeGrayImage] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class OrganizeGrayApplyRequest(BaseModel):
    names: list[str] = Field(min_length=1)
    ratio: float = Field(default=0.95, ge=0.0, le=1.0)
    sample: int = Field(default=1, ge=1, le=16)


class OrganizeGraySkip(BaseModel):
    name: str
    reason: str


class OrganizeGrayApply(BaseModel):
    converted: list[str] = Field(default_factory=list)
    skipped: list[OrganizeGraySkip] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class OrganizeCompressRequest(BaseModel):
    quality: int = Field(default=95, ge=1, le=100)
    maxKb: int = Field(default=3000, ge=0, le=200000)
    overwrite: bool = False


class OrganizeSplitRequest(BaseModel):
    overwrite: bool = False


class OrganizeSplitItem(BaseModel):
    source: str
    output: str
    paired: bool


class OrganizeSplitPair(BaseModel):
    base: str
    uncensored: list[str] = Field(default_factory=list)
    censored: str
    output: str


class OrganizeSplitPlan(BaseModel):
    inputDir: str
    inputKind: Literal["compressed", "original"]
    outputDir: str
    total: int
    pairs: list[OrganizeSplitPair] = Field(default_factory=list)
    items: list[OrganizeSplitItem] = Field(default_factory=list)
    problems: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    existing: int = 0
    canRun: bool
    reason: str = ""


class OrganizeMergeFixed(BaseModel):
    source: str
    logical: str
    output: str


class OrganizeMergeBatch(BaseModel):
    pages: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    output: str


class OrganizeMergeRun(BaseModel):
    pages: list[str] = Field(default_factory=list)
    batches: list[OrganizeMergeBatch] = Field(default_factory=list)


class OrganizeMergePlan(BaseModel):
    inputDir: str
    inputKind: Literal["censored", "compressed", "original"]
    outputDir: str
    target: int
    total: int
    fixed: list[OrganizeMergeFixed] = Field(default_factory=list)
    runs: list[OrganizeMergeRun] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    problems: list[str] = Field(default_factory=list)
    feasible: bool
    reason: str = ""
    fixedCount: int = 0
    singleCount: int = 0
    batchCount: int = 0
    outputCount: int = 0
    existing: int = 0


class OrganizeMergeRequest(BaseModel):
    target: int = Field(default=18, ge=1, le=500)
    quality: int = Field(default=95, ge=1, le=100)
    maxKb: int = Field(
        default=10240,
        ge=0,
        le=204800,
        description="optional size cap for merged JPEGs; 0 disables the cap",
    )
    overwrite: bool = False


class OrganizeRunRequest(BaseModel):
    grayNames: list[str] = Field(default_factory=list)
    grayRatio: float = Field(default=0.95, ge=0.0, le=1.0)
    graySample: int = Field(default=1, ge=1, le=16)
    quality: int = Field(default=95, ge=1, le=100)
    maxKb: int = Field(
        default=3000,
        ge=0,
        le=200000,
        description="size cap for compressed pages; 0 disables the cap",
    )
    target: int = Field(default=18, ge=1, le=500)
    mergeQuality: int = Field(default=95, ge=1, le=100)
    mergeMaxKb: int = Field(
        default=10240,
        ge=0,
        le=204800,
        description="optional size cap for merged JPEGs; 0 disables the cap",
    )
    overwrite: bool = False


# --------------------------------------------------------------------- upload


class UploadPlatformInfo(BaseModel):
    id: str
    name: str
    description: str
    ready: bool
    hint: str = ""
    mode: Literal["api", "browser"] = "api"
    authMode: Literal["cookie", "browser"] = "cookie"
    maxImages: Optional[int] = None
    maxImagesUnit: str = "upload"
    preferredFolder: Optional[str] = None
    handoffHint: str = ""


class UploadCredentialRequest(BaseModel):
    cookie: str = Field(min_length=1)
    userAgent: Optional[str] = None


class UploadCredentialStatus(BaseModel):
    configured: bool
    cookieNames: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    updated: Optional[float] = None


class UploadAccount(BaseModel):
    loggedIn: bool
    userId: Optional[str] = None
    username: Optional[str] = None
    avatar: Optional[str] = None
    message: str = ""
    browserOpen: bool = False


class UploadFolder(BaseModel):
    path: str
    name: str
    count: int
    bytes: int


class UploadImage(BaseModel):
    name: str
    path: str
    bytes: int
    width: Optional[int] = None
    height: Optional[int] = None
    excluded: bool = False
    reason: Optional[str] = None


class UploadImageList(BaseModel):
    folder: str
    images: list[UploadImage] = Field(default_factory=list)
    excludedCount: int = 0
    totalBytes: int = 0


class UploadStartRequest(BaseModel):
    platform: str
    folder: str
    names: list[str] = Field(default_factory=list)
    excludeCensored: bool = True
    delayMs: int = Field(default=1500, ge=0, le=30000)
    createDraft: bool = True
    title: Optional[str] = None
    category: Optional[str] = None
    cover: Optional[str] = None


class UploadedImage(BaseModel):
    name: str
    url: str
    width: Optional[int] = None
    height: Optional[int] = None
    size: Optional[int] = None


class UploadFailure(BaseModel):
    name: str
    error: str


class UploadDraft(BaseModel):
    aid: str
    editUrl: str


class UploadResult(BaseModel):
    platform: str
    folder: str
    uploaded: list[UploadedImage] = Field(default_factory=list)
    failed: list[UploadFailure] = Field(default_factory=list)
    html: str = ""
    markdown: str = ""
    draft: Optional[UploadDraft] = None
    message: str = ""
    fatal: bool = False
    mode: str = "api"
    handoffUrl: Optional[str] = None
    browserOpen: bool = False
