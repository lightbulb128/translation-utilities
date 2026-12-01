from __future__ import annotations

from typing import Literal, Optional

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
    # Source file stamp. Image URLs must carry it: page ids restart per workspace,
    # so a URL without it is served from the browser cache for a year.
    sourceVersion: str = ""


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


class CacheUsage(BaseModel):
    files: int = Field(default=0, ge=0)
    bytes: int = Field(default=0, ge=0)


class WorkspaceCache(BaseModel):
    root: str
    phases: dict[str, CacheUsage]
    total: CacheUsage
    busy: bool = False
    errors: list[str] = Field(default_factory=list)


class ClearWorkspaceCacheRequest(BaseModel):
    root: str


class ClearWorkspaceCacheResult(BaseModel):
    deleted: CacheUsage
    remaining: WorkspaceCache
    errors: list[str] = Field(default_factory=list)


class TranslateBox(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)


class TranslateMaskAsset(BaseModel):
    """A saved layout mask, at the detector's working resolution."""

    file: str
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class TranslateDetection(BaseModel):
    sourceVersion: str
    box: TranslateBox
    source: str = "text"
    score: float = 0.0
    textMask: Optional[TranslateMaskAsset] = None
    bubbleMask: Optional[TranslateMaskAsset] = None
    textMasks: list[TranslateMaskAsset] = Field(default_factory=list)
    bubbleMasks: list[TranslateMaskAsset] = Field(default_factory=list)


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
    detection: Optional[TranslateDetection] = None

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
    masks: dict[str, TranslateMaskAsset] = Field(default_factory=dict)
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
    detectionModel: Optional[str] = None
    ocrModel: Optional[str] = None
    ocrCount: int = 0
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


class TranslatePrompts(BaseModel):
    translation: str
    ocr: str


class WorkspacePhaseInfo(BaseModel):
    count: int = 0
    ready: bool = False
    detail: str = ""


class WorkspaceOverview(BaseModel):
    root: str
    phases: dict[str, WorkspacePhaseInfo] = Field(default_factory=dict)


class TranslateDetectRequest(BaseModel):
    pageIds: list[str] = Field(min_length=1)
    detectorId: str = Field(default="llm", min_length=1)
    modelId: str = ""
    skipAnnotated: bool = False


class TranslateOCRRequest(BaseModel):
    pageIds: list[str] = Field(min_length=1)
    ocrModelId: str = Field(default="llm", min_length=1)
    modelId: str = ""
    skipExisting: bool = True
    prompt: str = Field(default="", max_length=8000)


class TranslateRequest(BaseModel):
    pageIds: list[str] = Field(min_length=1)
    contextPages: int = Field(default=3, ge=0, le=50)
    modelId: str = Field(min_length=1)
    skipTranslated: bool = False
    missingOnly: bool = False
    prompt: str = Field(default="", max_length=8000)


class LLMModelOption(BaseModel):
    id: str
    model: str
    webSearch: bool = False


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
    ocrModelId: str = Field(default="llm", min_length=1)
    modelId: str = ""
    prompt: str = Field(default="", max_length=8000)


# ----------------------------------------------------------------- embed v3


class Embed3SelectionOp(BaseModel):
    """One additive or subtractive selection step in source-pixel coordinates."""

    kind: Literal["bubble", "rect", "mask"] = "bubble"
    mask: Optional[str] = None
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(default=1, ge=1)
    h: int = Field(default=1, ge=1)
    tolerance: int = Field(default=32, ge=0, le=255)
    grow: int = Field(default=0, ge=0, le=32)
    subtract: bool = False

    @model_validator(mode="after")
    def validate_mask(self):
        if self.kind == "mask" and (
            self.mask is None or len(self.mask) != 64
            or any(char not in "0123456789abcdef" for char in self.mask)
        ):
            raise ValueError("mask selections require a SHA-256 asset key")
        return self


class Embed3Border(BaseModel):
    # Fixed document pixels, so a ring keeps its weight when the font size changes.
    color: str = "#ffffff"
    width: float = Field(default=0.0, ge=0.0, le=500.0)


class Embed3PatchAsset(BaseModel):
    key: str = Field(pattern=r"^[0-9a-f]{64}$")
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    model: Literal["lama", "aot", "rorem", "flux2", "flux3"]
    seed: int = Field(ge=0, le=2147483647)


class Embed3FillOp(BaseModel):
    """A fill recorded with the exact selection it painted, so replay is stable.

    ``erase`` clears the raster layer back to the source pixels under its
    selection, so a brush stroke can undo earlier fills without deleting them.
    """

    id: str
    color: str = "sample"
    selection: list[Embed3SelectionOp] = Field(default_factory=list)
    bubbleId: Optional[str] = None
    visible: bool = True
    erase: bool = False
    patch: Optional[Embed3PatchAsset] = None


class Embed3SelectionSource(BaseModel):
    id: str
    kind: Literal["box", "text", "bubble", "cleanup"]
    name: str
    selection: list[Embed3SelectionOp]


class Embed3TextLayer(BaseModel):
    id: str
    name: str = ""
    visible: bool = True
    # Accepted lettering is rasterised into exports; unaccepted text is exported
    # through LabelPlus only. Nothing is accepted by default.
    accepted: bool = False
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    # Top-centre anchor. Imported text places this on the annotation box's top centre.
    anchorX: float
    y: float
    # Offset of the anchor inside the rendered bitmap (set by the renderer).
    anchorOffsetX: Optional[float] = None
    anchorOffsetY: Optional[float] = None
    text: str = ""
    fontId: str = ""
    fontSize: float = Field(default=48.0, gt=0)
    color: str = "#000000"
    vertical: bool = True
    rotation: float = 0.0
    features: list[str] = Field(default_factory=list)
    lineHeight: float = Field(default=1.2, gt=0)
    letterSpacing: float = 0.0
    borders: list[Embed3Border] = Field(default_factory=list)
    bubbleId: Optional[str] = None
    selections: list[Embed3SelectionSource] = Field(default_factory=list)
    renderedKey: str = ""
    # Measured size of the last rasterised block.
    w: int = Field(default=1, ge=0)
    h: int = Field(default=1, ge=0)
    # Derived: the persisted parameters no longer match the cached bitmap.
    needRender: bool = False


class Embed3PageDoc(BaseModel):
    version: Literal[3] = 3
    pageId: str
    sourceFile: str
    sourceVersion: str = ""
    rasterVersion: str = ""
    # Opacity of the single raster edit layer when composited over the scan.
    # New documents start at 70% so the untouched lettering stays visible for
    # comparison; 100% is one L press / click away.
    rasterOpacity: float = Field(default=0.7, ge=0.0, le=1.0)
    selection: list[Embed3SelectionOp] = Field(default_factory=list)
    fills: list[Embed3FillOp] = Field(default_factory=list)
    texts: list[Embed3TextLayer] = Field(default_factory=list)


class Embed3SelectionRequest(BaseModel):
    selection: list[Embed3SelectionOp] = Field(default_factory=list)


class Embed3SelectionPreview(BaseModel):
    url: str
    hash: str
    coverage: float
    pixels: int
    width: int
    height: int


class Embed3FillRequest(BaseModel):
    color: str = "sample"
    selection: Optional[list[Embed3SelectionOp]] = None
    preserveSelection: bool = False


class Embed3ModelFillRequest(BaseModel):
    """Inpaint the current selection with one of the local text-removal models."""

    model: Literal["lama", "aot", "rorem", "flux2", "flux3"] = "lama"
    selection: Optional[list[Embed3SelectionOp]] = None
    preserveSelection: bool = False
    seed: int = Field(default=0, ge=0, le=2147483647)
    prompt: str = ""
    flatFill: bool = True
    upsamplePrompt: bool = False


class Embed3ErasePoint(BaseModel):
    x: int
    y: int


class Embed3EraseRequest(BaseModel):
    """A round brush stroke in source pixels; the server rasterises the mask."""

    points: list[Embed3ErasePoint] = Field(min_length=1, max_length=4096)
    radius: int = Field(default=30, ge=1, le=400)


class Embed3ImportRequest(BaseModel):
    fontId: str = Field(min_length=1)
    # The operator's current text style: import inherits only these two values.
    lineHeight: float = Field(default=1.2, ge=0.2, le=2.5)
    overwrite: bool = False
    preview: bool = False


class Embed3Font(BaseModel):
    id: str
    name: str
    category: str = ""
    family: str = ""
    subfamily: str = ""
    postscript: str = ""
    features: list[str] = Field(default_factory=list)
    outlines: str = "ttf"
    sizeMb: float = 0.0


class Embed3Fonts(BaseModel):
    fonts: list[Embed3Font] = Field(default_factory=list)


class Embed3PageInfo(BaseModel):
    id: str
    name: str
    width: int
    height: int
    dpi: Optional[float] = None
    mode: str = "L"
    sourceVersion: str
    hasDocument: bool = False
    fillCount: int = 0
    textCount: int = 0
    renderedCount: int = 0
    translatedCount: int = 0
    hasExport: bool = False
    staleSource: bool = False


class Embed3WorkspaceInfo(BaseModel):
    root: str
    inputDir: str
    outputDir: str
    pages: list[Embed3PageInfo]


class Embed3ServiceStatus(BaseModel):
    fontCount: int = 0
    fontReady: bool = False
    outputDir: str = ""
    message: str = ""


class Embed3ImportEntry(BaseModel):
    id: str
    order: int
    kind: Literal["inside_bubble", "outside_bubble"]
    basic: Embed3TextLayer
    analyzed: Optional[Embed3TextLayer] = None
    cleanup: Optional[Embed3FillOp] = None
    warnings: list[str] = Field(default_factory=list)


class Embed3ImportChoice(BaseModel):
    id: str
    importText: bool = True
    useAnalysis: bool = True
    applyCleanup: bool = False
    cleanupMode: Optional[Literal["none", "color", "lama", "aot", "rorem", "flux2", "flux3"]] = None
    maskId: Optional[str] = None
    maskGrow: int = Field(default=0, ge=0, le=64)
    seed: int = Field(default=0, ge=0, le=2147483647)
    prompt: str = Field(default="", max_length=4000)
    flatFill: bool = True
    upsamplePrompt: bool = False


class Embed3CleanupState(BaseModel):
    id: str
    status: Literal["none", "pending", "ready"]
    key: str = ""
    warnings: list[str] = Field(default_factory=list)


class Embed3ImportGenerateRequest(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    choices: list[Embed3ImportChoice]
    removeRaster: bool = False


class Embed3ImportResult(BaseModel):
    created: list[str] = Field(default_factory=list)
    updated: list[str] = Field(default_factory=list)
    document: Embed3PageDoc
    warnings: list[str] = Field(default_factory=list)
    cleanup: list[Embed3FillOp] = Field(default_factory=list)
    token: str = ""
    previewUrl: str = ""
    cleanupPreviewUrl: str = ""
    entries: list[Embed3ImportEntry] = Field(default_factory=list)


class Embed3ImportApplyRequest(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    includeCleanup: bool = False
    choices: Optional[list[Embed3ImportChoice]] = None
    showCleaned: bool = False
    # Drop the page's existing raster fills before the new cleanup fills are added.
    removeRaster: bool = False
    selectedId: Optional[str] = None
    original: bool = False
    # Preview-only: opacity of the cleaned raster layer in the proposed result.
    cleanupOpacity: float = Field(default=1.0, ge=0.0, le=1.0)


class Embed3ImportPreviewResult(BaseModel):
    url: str
    states: list[Embed3CleanupState] = Field(default_factory=list)
    layers: list[Embed3TextLayer] = Field(default_factory=list)


class Embed3ExportRequest(BaseModel):
    pageIds: list[str] = Field(default_factory=list)
    overwrite: bool = False


class Embed3ExportStatus(BaseModel):
    dir: str
    total: int
    existing: int
    samples: list[str] = Field(default_factory=list)
    unaccepted: int = 0


class Embed3LabelPlusStatus(BaseModel):
    path: str
    filename: str
    exists: bool


class Embed3LabelPlusRequest(BaseModel):
    overwrite: bool = False


class Embed3LabelPlusExport(BaseModel):
    path: str
    pages: int
    labels: int
    accepted: int


# ------------------------------------------------------------------ organize


class OrganizeFolderInfo(BaseModel):
    path: str
    exists: bool
    count: int = 0
    # Size of the largest image; the UI estimates PNG output from it.
    largestBytes: int = 0


class OrganizeInfo(BaseModel):
    root: str
    finalDir: str
    original: OrganizeFolderInfo
    transparency: OrganizeFolderInfo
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
    ratio: float = 0.98
    sample: int = 1
    threshold: int = 10
    candidates: list[OrganizeGrayImage] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class OrganizeGrayApplyRequest(BaseModel):
    names: list[str] = Field(min_length=1)
    ratio: float = Field(default=0.98, ge=0.0, le=1.0)
    sample: int = Field(default=1, ge=1, le=16)


class OrganizeGraySkip(BaseModel):
    name: str
    reason: str


class OrganizeGrayApply(BaseModel):
    converted: list[str] = Field(default_factory=list)
    skipped: list[OrganizeGraySkip] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class OrganizeTransparencyRequest(BaseModel):
    tolerance: int = Field(default=10, ge=0, le=255)
    target: Literal["white", "black"] = "white"
    overwrite: bool = False


class OrganizeCompressRequest(BaseModel):
    source: Literal["original", "transparency"] = "original"
    quality: int = Field(default=95, ge=1, le=100)
    maxKb: int = Field(default=3000, ge=0, le=200000)
    downscaleFactor: float = Field(
        default=1,
        gt=0,
        le=1,
        description="pixel-area scale applied to each compressed page",
    )
    outputFormat: Literal["jpg", "png"] = "jpg"
    overwrite: bool = False


class OrganizeSplitRequest(BaseModel):
    source: Optional[Literal["original", "transparency", "compressed"]] = None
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
    inputKind: Literal["compressed", "original", "transparency"]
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
    inputKind: Literal["censored", "compressed", "original", "transparency"]
    outputDir: str
    outputFormat: Literal["jpg", "png"] = "jpg"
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
    source: Optional[
        Literal["original", "transparency", "compressed", "censored"]
    ] = None
    target: int = Field(default=18, ge=1, le=500)
    quality: int = Field(default=95, ge=1, le=100)
    maxKb: int = Field(
        default=10240,
        ge=0,
        le=204800,
        description="optional size cap for merged images; 0 disables the cap",
    )
    outputFormat: Literal["jpg", "png"] = "jpg"
    overwrite: bool = False


class OrganizeRunRequest(BaseModel):
    grayNames: list[str] = Field(default_factory=list)
    grayRatio: float = Field(default=0.98, ge=0.0, le=1.0)
    graySample: int = Field(default=1, ge=1, le=16)
    transparency: bool = False
    transparencyTolerance: int = Field(default=10, ge=0, le=255)
    transparencyTarget: Literal["white", "black"] = "white"
    compressSource: Optional[Literal["original", "transparency"]] = None
    splitSource: Optional[
        Literal["original", "transparency", "compressed"]
    ] = None
    mergeSource: Optional[
        Literal["original", "transparency", "compressed", "censored"]
    ] = None
    quality: int = Field(default=95, ge=1, le=100)
    maxKb: int = Field(
        default=3000,
        ge=0,
        le=200000,
        description="size cap for compressed pages; 0 disables the cap",
    )
    downscaleFactor: float = Field(
        default=1,
        gt=0,
        le=1,
        description="pixel-area scale applied to each compressed page",
    )
    outputFormat: Literal["jpg", "png"] = "jpg"
    target: int = Field(default=18, ge=1, le=500)
    mergeQuality: int = Field(default=95, ge=1, le=100)
    mergeMaxKb: int = Field(
        default=10240,
        ge=0,
        le=204800,
        description="optional size cap for merged images; 0 disables the cap",
    )
    mergeOutputFormat: Literal["jpg", "png"] = "jpg"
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
    # Thumbnail URL version: file paths repeat across workspaces.
    version: str = "0"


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
