export type Crop = { x: number; y: number; w: number; h: number }

export type PageTransform = {
  angle: number
  crop: Crop
  scaleX: number
  scaleY: number
  status: 'raw' | 'generated' | 'adjusted' | 'reviewed'
  warning: string | null
}

export type PageInfo = {
  id: string
  name: string
  width: number
  height: number
  dpi: number | null
  mode: string
  transform: PageTransform
  /** Source file stamp; every image URL must carry it or the browser serves stale pixels. */
  sourceVersion: string
}

export type Settings = {
  scanDir: string
  outDir: string
}

export type WorkspaceInfo = {
  root: string
  scanDir: string
  outDir: string
  pages: PageInfo[]
  settings: Settings
}

export type JobStream = {
  chars: number
  tokens: number
  result: boolean
  seconds: number
}

export type Job = {
  id: string
  kind: string
  status: 'queued' | 'running' | 'done' | 'error' | 'cancelled'
  total: number
  done: number
  current: string | null
  message: string
  errors: string[]
  result: Record<string, unknown> | null
  stream?: JobStream | null
  created: number
  updated: number
  finished: number | null
  cancelRequested: boolean
}

export type SizePolicy = 'individual' | 'interior' | 'uniform'
export type SizeMode = 'any' | 'previous' | 'next' | 'custom'
export type SizeSpec = { w: number; h: number }

export type TranslateBox = { x: number; y: number; w: number; h: number }
export type TranslateMaskAsset = { file: string; width: number; height: number }
export type TranslateDetection = {
  sourceVersion: string
  box: TranslateBox
  source: string
  score: number
  textMask?: TranslateMaskAsset | null
  bubbleMask?: TranslateMaskAsset | null
  textMasks?: TranslateMaskAsset[]
  bubbleMasks?: TranslateMaskAsset[]
}
export type TranslateBubble = {
  id: string
  box: TranslateBox
  kind: 'inside_bubble' | 'outside_bubble'
  direction: 'vertical' | 'horizontal' | 'unknown'
  order: number
  text: string
  translation: string
  translationLocked: boolean
  origin: 'human' | 'ai'
  edited: boolean
  detection?: TranslateDetection | null
}
export type TranslatePageDoc = {
  version: 1
  pageId: string
  sourceFile: string
  sourceVersion: string
  summary: string
  summaryEdited: boolean
  bubbles: TranslateBubble[]
  masks: Record<string, TranslateMaskAsset>
  detected: boolean
  detectionModel: string | null
  translationModel: string | null
  detectionPromptVersion: string | null
  translationPromptVersion: string | null
  ocrModel: string | null
  ocrPromptVersion: string | null
  inputTokens: number
  outputTokens: number
  lastError: string | null
}
export type TranslateWorkContext = { summary: string; inputTokens: number; outputTokens: number }
export type TranslatePageInfo = {
  id: string
  name: string
  width: number
  height: number
  dpi: number | null
  mode: string
  sourceVersion: string
  hasDocument: boolean
  bubbleCount: number
  detected: boolean
  detectionModel: string | null
  ocrModel: string | null
  ocrCount: number
  translatedCount: number
  staleSource: boolean
  staleDetection: boolean
  staleTranslation: boolean
  lastError: string | null
}
export type TranslateWorkspaceInfo = {
  root: string
  inputDir: string
  outputDir: string
  workContext: TranslateWorkContext
  pages: TranslatePageInfo[]
}
export type LabelPlusExport = {
  path: string
  pages: number
  labels: number
  untranslated: number
}

export type LLMModelOption = { id: string; model: string }
export type LLMStatus = {
  configured: boolean
  models: LLMModelOption[]
  defaultModelId: string | null
}

export type VisionModelOption = {
  id: string
  label: string
  available: boolean
  downloaded: boolean
  loaded: boolean
  detail: string | null
}
export type VisionStatus = {
  modelDir: string
  device: 'cuda' | 'cpu'
  detectors: VisionModelOption[]
  ocrModels: VisionModelOption[]
}

export type EmbedBox = { x: number; y: number; w: number; h: number }

export type EmbedRasterLayer = {
  kind: 'raster'
  id: string
  name: string
  visible: boolean
  opacity: number
  x: number
  y: number
  w: number
  h: number
  image: string
  mask: string | null
  bubbleId: string | null
}

export type EmbedTextLayer = {
  kind: 'text'
  id: string
  name: string
  visible: boolean
  opacity: number
  x: number
  y: number
  w: number
  h: number
  text: string
  fontSize: number
  lineHeight: number
  columnGap: number
  color: string
  bubbleId: string | null
}

export type EmbedLayer = EmbedRasterLayer | EmbedTextLayer

export type EmbedPageDoc = {
  version: 1
  pageId: string
  sourceFile: string
  sourceVersion: string
  layers: EmbedLayer[]
}

export type EmbedPageInfo = {
  id: string
  name: string
  width: number
  height: number
  dpi: number | null
  mode: string
  sourceVersion: string
  hasDocument: boolean
  layerCount: number
  textCount: number
  patchCount: number
  translatedCount: number
  staleSource: boolean
  lastError: string | null
}

export type EmbedWorkspaceInfo = {
  root: string
  inputDir: string
  outputDir: string
  pages: EmbedPageInfo[]
}

export type EmbedServiceStatus = {
  comfyReachable: boolean
  workflow: string | null
  workflowError: string | null
  fontReady: boolean
  fontName: string
  message: string
}

export type EmbedExportInfo = {
  path: string
  filename: string
  width: number
  height: number
  mode: 'gray' | 'rgb'
  layers: number
}

export type EmbedExportStatus = {
  dir: string
  total: number
  existing: number
  samples: string[]
}

export type Embed3SelectionOp = {
  kind: 'bubble' | 'rect' | 'mask'
  mask?: string | null
  x: number
  y: number
  w: number
  h: number
  tolerance: number
  grow: number
  subtract: boolean
}

export type Embed3Border = { color: string; width: number }

export type Embed3FillOp = {
  id: string
  color: string
  selection: Embed3SelectionOp[]
  bubbleId?: string | null
  visible?: boolean
}

export type Embed3TextLayer = {
  id: string
  name: string
  visible: boolean
  opacity: number
  anchorX: number
  y: number
  anchorOffsetX?: number | null
  anchorOffsetY?: number | null
  text: string
  fontId: string
  fontSize: number
  color: string
  vertical: boolean
  accepted: boolean
  rotation: number
  features: string[]
  lineHeight: number
  letterSpacing: number
  borders: Embed3Border[]
  bubbleId?: string | null
  selections?: Embed3SelectionSource[]
  renderedKey: string
  w: number
  h: number
  needRender: boolean
}

export type Embed3SelectionSource = {
  id: string
  kind: 'box' | 'text' | 'bubble' | 'cleanup'
  name: string
  selection: Embed3SelectionOp[]
}

export type Embed3ImportChoice = {
  id: string
  importText: boolean
  useAnalysis: boolean
  applyCleanup: boolean
}

export type Embed3ImportEntry = {
  id: string
  order: number
  kind: 'inside_bubble' | 'outside_bubble'
  basic: Embed3TextLayer
  analyzed?: Embed3TextLayer | null
  cleanup?: Embed3FillOp | null
  warnings: string[]
}

export type Embed3PageDoc = {
  version: 3
  pageId: string
  sourceFile: string
  sourceVersion: string
  rasterVersion: string
  rasterOpacity: number
  selection: Embed3SelectionOp[]
  fills: Embed3FillOp[]
  texts: Embed3TextLayer[]
}

export type Embed3PageInfo = {
  id: string
  name: string
  width: number
  height: number
  dpi: number | null
  mode: string
  sourceVersion: string
  hasDocument: boolean
  fillCount: number
  textCount: number
  renderedCount: number
  translatedCount: number
  hasExport: boolean
  staleSource: boolean
}

export type Embed3WorkspaceInfo = {
  root: string
  inputDir: string
  outputDir: string
  pages: Embed3PageInfo[]
}

export type Embed3ServiceStatus = {
  fontCount: number
  fontReady: boolean
  outputDir: string
  message: string
}

export type Embed3Font = {
  id: string
  name: string
  family: string
  subfamily: string
  postscript: string
  features: string[]
  outlines: 'ttf' | 'cff'
  sizeMb: number
}

export type Embed3Fonts = { fonts: Embed3Font[] }

export type Embed3SelectionPreview = {
  url: string
  hash: string
  coverage: number
  pixels: number
  width: number
  height: number
}

export type Embed3ImportResult = {
  created: string[]
  updated: string[]
  document: Embed3PageDoc
  warnings: string[]
  cleanup: Embed3FillOp[]
  token: string
  previewUrl: string
  cleanupPreviewUrl: string
  entries: Embed3ImportEntry[]
}

export type Embed3ExportStatus = {
  dir: string
  total: number
  existing: number
  samples: string[]
  unaccepted: number
}

export type Embed3LabelPlusStatus = {
  path: string
  filename: string
  exists: boolean
}

export type Embed3LabelPlusExport = {
  path: string
  pages: number
  labels: number
  accepted: number
}

export type OrganizeFolderInfo = {
  path: string
  exists: boolean
  count: number
}

export type OrganizeInfo = {
  root: string
  finalDir: string
  original: OrganizeFolderInfo
  compressed: OrganizeFolderInfo
  censored: OrganizeFolderInfo
  merged: OrganizeFolderInfo
}

export type OrganizeGrayImage = {
  name: string
  mode: string
  width: number
  height: number
  grayRatio: number
}

export type OrganizeGrayScan = {
  dir: string
  total: number
  ratio: number
  sample: number
  threshold: number
  candidates: OrganizeGrayImage[]
  errors: string[]
}

export type OrganizeGraySkip = { name: string; reason: string }

export type OrganizeGrayApply = {
  converted: string[]
  skipped: OrganizeGraySkip[]
  errors: string[]
}

export type OrganizeSplitItem = {
  source: string
  output: string
  paired: boolean
}

export type OrganizeSplitPair = {
  base: string
  uncensored: string[]
  censored: string
  output: string
}

export type OrganizeSplitPlan = {
  inputDir: string
  inputKind: 'compressed' | 'original'
  outputDir: string
  total: number
  pairs: OrganizeSplitPair[]
  items: OrganizeSplitItem[]
  problems: string[]
  warnings: string[]
  existing: number
  canRun: boolean
  reason: string
}

export type OrganizeMergeFixed = {
  source: string
  logical: string
  output: string
}

export type OrganizeMergeBatch = {
  pages: string[]
  sources: string[]
  output: string
}

export type OrganizeMergeRun = {
  pages: string[]
  batches: OrganizeMergeBatch[]
}

export type OrganizeMergePlan = {
  inputDir: string
  inputKind: 'censored' | 'compressed' | 'original'
  outputDir: string
  target: number
  total: number
  fixed: OrganizeMergeFixed[]
  runs: OrganizeMergeRun[]
  outputs: string[]
  warnings: string[]
  problems: string[]
  feasible: boolean
  reason: string
  fixedCount: number
  singleCount: number
  batchCount: number
  outputCount: number
  existing: number
}

export type OrganizeCompressOptions = {
  quality: number
  maxKb: number
  overwrite: boolean
}

export type OrganizeMergeOptions = {
  target: number
  quality: number
  maxKb: number
  overwrite: boolean
}

export type OrganizeRunOptions = OrganizeMergeOptions & {
  grayNames: string[]
  grayRatio: number
  graySample: number
  mergeQuality: number
  mergeMaxKb: number
}

export type OrganizeStepResult = {
  skipped?: boolean
  reason?: string
  message?: string
  files?: string[]
  outputs?: string[]
  copied?: number
  converted?: string[]
  warnings?: string[]
  errors?: string[]
}

export type OrganizeRunResult = {
  gray: OrganizeStepResult
  compress: OrganizeStepResult
  split: OrganizeStepResult
  merge: OrganizeStepResult
  message: string
}

export type UploadPlatform = {
  id: string
  name: string
  description: string
  ready: boolean
  hint: string
  mode: 'api' | 'browser'
  authMode: 'cookie' | 'browser'
  maxImages: number | null
  maxImagesUnit: string
  preferredFolder: string | null
  handoffHint: string
}

export type UploadCredentialStatus = {
  configured: boolean
  cookieNames: string[]
  missing: string[]
  updated: number | null
}

export type UploadAccount = {
  loggedIn: boolean
  userId: string | null
  username: string | null
  avatar: string | null
  message: string
  browserOpen?: boolean
}

export type UploadFolder = {
  path: string
  name: string
  count: number
  bytes: number
}

export type UploadImage = {
  name: string
  path: string
  bytes: number
  width: number | null
  height: number | null
  excluded: boolean
  reason: string | null
  /** File stamp used to version the thumbnail URL. */
  version: string
}

export type UploadImageList = {
  folder: string
  images: UploadImage[]
  excludedCount: number
  totalBytes: number
}

export type UploadStartOptions = {
  platform: string
  folder: string
  names: string[]
  excludeCensored: boolean
  delayMs: number
  createDraft: boolean
  title: string | null
  category: string | null
  cover: string | null
}

export type UploadedImage = {
  name: string
  url: string
  width: number | null
  height: number | null
  size: number | null
}

export type UploadFailure = { name: string; error: string }

export type UploadDraft = { aid: string; editUrl: string }

export type UploadResult = {
  platform: string
  folder: string
  uploaded: UploadedImage[]
  failed: UploadFailure[]
  html: string
  markdown: string
  draft: UploadDraft | null
  message: string
  fatal: boolean
  mode: string
  handoffUrl: string | null
  browserOpen: boolean
}

const JSON_HEADERS = { 'Content-Type': 'application/json' }

function isJsonResponse(response: Response) {
  const type = response.headers.get('content-type') ?? ''
  return type.includes('application/json') || type.includes('+json')
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  // JSON always describes the currently open workspace; never let the browser
  // replay a cached body from a previous one.
  const response = await fetch(path, { cache: 'no-store', headers: JSON_HEADERS, ...init })
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      if (isJsonResponse(response)) {
        const body = (await response.json()) as { detail?: unknown }
        if (typeof body.detail === 'string') detail = body.detail
        else if (body.detail) detail = JSON.stringify(body.detail)
      } else {
        const text = (await response.text()).trim()
        if (text) detail = `${detail}: ${text.slice(0, 200)}`
      }
    } catch {
      /* keep the status text */
    }
    throw new Error(detail)
  }
  if (response.status === 204) return undefined as T
  if (!isJsonResponse(response)) {
    const text = (await response.text()).trim()
    const hint = text.startsWith('<')
      ? 'the server returned HTML instead of JSON; restart the backend so the current API routes are loaded'
      : text.slice(0, 200)
    throw new Error(
      `Expected JSON from ${path} but got ${response.headers.get('content-type') ?? 'unknown content'}: ${hint}`,
    )
  }
  return (await response.json()) as T
}

export const api = {
  health: () => request<{ ok: boolean; workspace: string | null }>('/api/health'),

  pickFolder: () => request<{ path: string | null }>('/api/dialog/pick-folder', { method: 'POST' }),

  openWorkspace: (path: string) =>
    request<WorkspaceInfo>('/api/workspace/open', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),

  workspace: () => request<WorkspaceInfo>('/api/workspace'),

  closeWorkspace: () => request<{ ok: boolean }>('/api/workspace/close', { method: 'POST' }),

  savePages: (pages: Record<string, PageTransform>) =>
    request<{ ok: boolean; saved: number }>('/api/pages', {
      method: 'PUT',
      body: JSON.stringify({ pages }),
    }),

  generate: (options: {
    scope: 'all' | 'page'
    pageIds: string[]
    sizePolicy: SizePolicy
    sizeMode: SizeMode
    customSize?: SizeSpec | null
  }) =>
    request<Job>('/api/align/generate', {
      method: 'POST',
      body: JSON.stringify(options),
    }),

  export: (pageIds: string[], overwrite = false) =>
    request<Job>('/api/align/export', {
      method: 'POST',
      body: JSON.stringify({ pageIds, overwrite }),
    }),

  outputStatus: (pageIds: string[]) =>
    request<{ dir: string; total: number; existing: number; samples: string[] }>(
      `/api/output/status?pageIds=${encodeURIComponent(pageIds.join(','))}`,
    ),

  job: (id: string) => request<Job>(`/api/jobs/${id}`),

  previewUrl: (pageId: string, size: 'thumb' | 'mid' | 'hi', version: string) =>
    `/api/pages/${encodeURIComponent(pageId)}/preview?size=${size}&v=${encodeURIComponent(version)}`,

  translateWorkspace: () => request<TranslateWorkspaceInfo>('/api/translate/pages'),

  translatePage: (pageId: string) =>
    request<TranslatePageDoc>(`/api/translate/pages/${encodeURIComponent(pageId)}`),

  saveTranslatePage: (document: TranslatePageDoc) =>
    request<{ ok: boolean }>(`/api/translate/pages/${encodeURIComponent(document.pageId)}`, {
      method: 'PUT',
      body: JSON.stringify(document),
    }),

  saveTranslateWorkContext: (context: Pick<TranslateWorkContext, 'summary'>) =>
    request<{ ok: boolean }>('/api/translate/context', {
      method: 'PUT',
      body: JSON.stringify(context),
    }),

  labelPlusStatus: () =>
    request<{ path: string; filename: string; exists: boolean }>('/api/translate/export/status'),

  exportLabelPlus: (overwrite = false) =>
    request<LabelPlusExport>('/api/translate/export/labelplus', {
      method: 'POST',
      body: JSON.stringify({ overwrite }),
    }),

  llmStatus: () => request<LLMStatus>('/api/llm/status'),

  visionStatus: () => request<VisionStatus>('/api/vision/status'),

  testLLM: (modelId: string) =>
    request<{ ok: boolean; model: string; inputTokens: number; outputTokens: number }>('/api/llm/test', {
      method: 'POST',
      body: JSON.stringify({ modelId }),
    }),

  detectPages: (pageIds: string[], detectorId: string, modelId: string, skipAnnotated = false) =>
    request<Job>('/api/translate/detect', {
      method: 'POST',
      body: JSON.stringify({ pageIds, detectorId, modelId, skipAnnotated }),
    }),

  ocrPages: (pageIds: string[], ocrModelId: string, modelId: string, skipExisting = true) =>
    request<Job>('/api/translate/ocr', {
      method: 'POST',
      body: JSON.stringify({ pageIds, ocrModelId, modelId, skipExisting }),
    }),

  runTranslation: (pageIds: string[], contextPages: number, modelId: string, skipTranslated = false, missingOnly = false) =>
    request<Job>('/api/translate/run', {
      method: 'POST',
      body: JSON.stringify({ pageIds, contextPages, modelId, skipTranslated, missingOnly }),
    }),

  clearTranslateDetection: (pageId: string) =>
    request<TranslatePageDoc>(`/api/translate/pages/${encodeURIComponent(pageId)}/clear-detection`, {
      method: 'POST',
    }),

  clearTranslateTranslation: (pageId: string) =>
    request<TranslatePageDoc>(`/api/translate/pages/${encodeURIComponent(pageId)}/clear-translation`, {
      method: 'POST',
    }),

  clearTranslateOcr: (pageId: string) =>
    request<TranslatePageDoc>(`/api/translate/pages/${encodeURIComponent(pageId)}/clear-ocr`, {
      method: 'POST',
    }),

  reocrBubble: (pageId: string, bubbleId: string, ocrModelId: string, modelId: string) =>
    request<Job>(`/api/translate/pages/${encodeURIComponent(pageId)}/ocr`, {
      method: 'POST',
      body: JSON.stringify({ bubbleId, ocrModelId, modelId }),
    }),

  cancelJob: (id: string) => request<Job>(`/api/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  translateImageUrl: (pageId: string, size: 'thumb' | 'mid' | 'hi', version: string) =>
    `/api/translate/pages/${encodeURIComponent(pageId)}/image?size=${size}&v=${encodeURIComponent(version)}`,

  translateMaskUrl: (pageId: string, kind: 'text' | 'bubble' | 'panel', version: string) =>
    `/api/translate/pages/${encodeURIComponent(pageId)}/mask?kind=${kind}&v=${encodeURIComponent(version)}`,

  embedWorkspace: () => request<EmbedWorkspaceInfo>('/api/embed/pages'),

  embedStatus: () => request<EmbedServiceStatus>('/api/embed/status'),

  embedPage: (pageId: string) =>
    request<EmbedPageDoc>(`/api/embed/pages/${encodeURIComponent(pageId)}`),

  saveEmbedPage: (document: EmbedPageDoc) =>
    request<EmbedPageDoc>(`/api/embed/pages/${encodeURIComponent(document.pageId)}`, {
      method: 'PUT',
      body: JSON.stringify(document),
    }),

  syncEmbedPage: (pageId: string) =>
    request<{ created: number; layers: string[] }>(
      `/api/embed/pages/${encodeURIComponent(pageId)}/sync`,
      { method: 'POST' },
    ),

  saveEmbedMask: async (pageId: string, layerId: string, blob: Blob) => {
    const response = await fetch(
      `/api/embed/pages/${encodeURIComponent(pageId)}/layers/${encodeURIComponent(layerId)}/mask`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'image/png' },
        body: blob,
      },
    )
    if (!response.ok) throw new Error(`mask upload failed (${response.status})`)
    return (await response.json()) as { ok: boolean; mask: string }
  },

  removeEmbedRegions: (pageId: string, regions: EmbedBox[], prompt?: string) =>
    request<Job>(`/api/embed/pages/${encodeURIComponent(pageId)}/remove`, {
      method: 'POST',
      body: JSON.stringify({ regions, prompt: prompt ?? null }),
    }),

  exportEmbed: (pageIds: string[], format: 'psd' | 'png', overwrite = false) =>
    request<Job>('/api/embed/export', {
      method: 'POST',
      body: JSON.stringify({ pageIds, format, overwrite }),
    }),

  embedExportStatus: (pageIds: string[], format: 'psd' | 'png') =>
    request<EmbedExportStatus>(
      `/api/embed/export/status?format=${format}&pageIds=${encodeURIComponent(pageIds.join(','))}`,
    ),

  embedImageUrl: (pageId: string, size: 'thumb' | 'mid' | 'hi', version: string) =>
    `/api/embed/pages/${encodeURIComponent(pageId)}/image?size=${size}&v=${encodeURIComponent(version)}`,

  embedLayerImageUrl: (pageId: string, layerId: string, version: string) =>
    `/api/embed/pages/${encodeURIComponent(pageId)}/layers/${encodeURIComponent(layerId)}/image?v=${encodeURIComponent(version)}`,

  embedLayerMaskUrl: (pageId: string, layerId: string, version: string) =>
    `/api/embed/pages/${encodeURIComponent(pageId)}/layers/${encodeURIComponent(layerId)}/mask?v=${encodeURIComponent(version)}`,

  embedTextUrl: (pageId: string, layer: EmbedTextLayer, version: number) => {
    const key = [layer.text, layer.fontSize, layer.lineHeight, layer.columnGap, layer.color, version]
      .join('|')
    return `/api/embed/pages/${encodeURIComponent(pageId)}/layers/${encodeURIComponent(layer.id)}/text?v=${encodeURIComponent(key)}`
  },

  embed3Status: () => request<Embed3ServiceStatus>('/api/embed3/status'),

  embed3Fonts: () => request<Embed3Fonts>('/api/embed3/fonts'),

  embed3FontSampleUrl: (fontId: string, text: string, size: number, vertical: boolean) =>
    `/api/embed3/fonts/${encodeURIComponent(fontId)}/sample?text=${encodeURIComponent(text)}&size=${size}&vertical=${vertical}`,

  embed3Workspace: () => request<Embed3WorkspaceInfo>('/api/embed3/pages'),

  embed3Page: (pageId: string) =>
    request<Embed3PageDoc>(`/api/embed3/pages/${encodeURIComponent(pageId)}`),

  saveEmbed3Page: (document: Embed3PageDoc) =>
    request<Embed3PageDoc>(`/api/embed3/pages/${encodeURIComponent(document.pageId)}`, {
      method: 'PUT',
      body: JSON.stringify(document),
    }),

  embed3SourceUrl: (pageId: string, size: 'thumb' | 'mid' | 'hi', version = 0, stamp = '') =>
    `/api/embed3/pages/${encodeURIComponent(pageId)}/source?size=${size}&v=${version}&s=${encodeURIComponent(stamp)}`,

  embed3PreviewUrl: (pageId: string, size: 'thumb' | 'mid' | 'hi', version = 0, stamp = '') =>
    `/api/embed3/pages/${encodeURIComponent(pageId)}/preview?size=${size}&v=${version}&s=${encodeURIComponent(stamp)}`,

  embed3Selection: (pageId: string, selection: Embed3SelectionOp[], size: 'thumb' | 'mid' | 'hi' = 'hi') =>
    request<Embed3SelectionPreview>(
      `/api/embed3/pages/${encodeURIComponent(pageId)}/selection?size=${size}`,
      { method: 'POST', body: JSON.stringify({ selection }) },
    ),

  embed3Fill: (pageId: string, color: string, selection?: Embed3SelectionOp[], preserveSelection = false) =>
    request<Embed3PageDoc>(`/api/embed3/pages/${encodeURIComponent(pageId)}/fill`, {
      method: 'POST',
      body: JSON.stringify({ color, selection: selection ?? null, preserveSelection }),
    }),

  embed3RenderText: (pageId: string, layerId: string) =>
    request<Embed3TextLayer>(
      `/api/embed3/pages/${encodeURIComponent(pageId)}/texts/${encodeURIComponent(layerId)}/render`,
      { method: 'POST' },
    ),

  embed3TextUrl: (pageId: string, layerId: string, key: string) =>
    `/api/embed3/pages/${encodeURIComponent(pageId)}/texts/${encodeURIComponent(layerId)}.png?v=${encodeURIComponent(key)}`,

  embed3ImportTexts: (pageId: string, requestBody: {
    fontId: string
    lineHeight: number
    overwrite: boolean
    preview: boolean
  }) =>
    request<Embed3ImportResult>(`/api/embed3/pages/${encodeURIComponent(pageId)}/import-texts`, {
      method: 'POST',
      body: JSON.stringify(requestBody),
    }),

  embed3ApplyImport: (pageId: string, token: string, choices: Embed3ImportChoice[], removeRaster = false) =>
    request<Embed3ImportResult>(`/api/embed3/pages/${encodeURIComponent(pageId)}/import-texts/apply`, {
      method: 'POST',
      body: JSON.stringify({ token, choices, removeRaster }),
    }),

  embed3PreviewImport: (
    pageId: string, token: string, choices: Embed3ImportChoice[], showCleaned: boolean, removeRaster = false,
  ) =>
    request<{ url: string }>(`/api/embed3/pages/${encodeURIComponent(pageId)}/import-texts/preview`, {
      method: 'POST',
      body: JSON.stringify({ token, choices, showCleaned, removeRaster }),
    }),

  embed3Export: (pageIds: string[], overwrite = false) =>
    request<Job>('/api/embed3/export', {
      method: 'POST',
      body: JSON.stringify({ pageIds, overwrite }),
    }),

  embed3ExportStatus: (pageIds: string[]) =>
    request<Embed3ExportStatus>(
      `/api/embed3/export/status?pageIds=${encodeURIComponent(pageIds.join(','))}`,
    ),

  embed3LabelPlusStatus: () => request<Embed3LabelPlusStatus>('/api/embed3/labelplus/status'),

  embed3LabelPlus: (overwrite = false) =>
    request<Embed3LabelPlusExport>('/api/embed3/labelplus', {
      method: 'POST',
      body: JSON.stringify({ overwrite }),
    }),

  organizeInfo: () => request<OrganizeInfo>('/api/organize/info'),

  organizeGray: (ratio = 0.95, sample = 3) =>
    request<OrganizeGrayScan>(
      `/api/organize/grayscale?ratio=${ratio}&sample=${sample}`,
    ),

  organizeGrayApply: (names: string[], ratio = 0.95, sample = 3) =>
    request<OrganizeGrayApply>('/api/organize/grayscale/apply', {
      method: 'POST',
      body: JSON.stringify({ names, ratio, sample }),
    }),

  organizeCompress: (options: OrganizeCompressOptions) =>
    request<Job>('/api/organize/compress', {
      method: 'POST',
      body: JSON.stringify(options),
    }),

  organizeSplitPlan: () => request<OrganizeSplitPlan>('/api/organize/split'),

  organizeSplit: (overwrite = false) =>
    request<Job>('/api/organize/split', {
      method: 'POST',
      body: JSON.stringify({ overwrite }),
    }),

  organizeMergePlan: (target: number) =>
    request<OrganizeMergePlan>(`/api/organize/merge?target=${target}`),

  organizeMerge: (options: OrganizeMergeOptions) =>
    request<Job>('/api/organize/merge', {
      method: 'POST',
      body: JSON.stringify(options),
    }),

  organizeRun: (options: OrganizeRunOptions) =>
    request<Job>('/api/organize/run', {
      method: 'POST',
      body: JSON.stringify(options),
    }),

  uploadPlatforms: () => request<UploadPlatform[]>('/api/upload/platforms'),

  uploadCredentialStatus: (platform: string) =>
    request<UploadCredentialStatus>(
      `/api/upload/platforms/${encodeURIComponent(platform)}/credentials`,
    ),

  saveUploadCredentials: (platform: string, cookie: string, userAgent: string | null = null) =>
    request<UploadCredentialStatus>(
      `/api/upload/platforms/${encodeURIComponent(platform)}/credentials`,
      { method: 'PUT', body: JSON.stringify({ cookie, userAgent }) },
    ),

  clearUploadCredentials: (platform: string) =>
    request<UploadCredentialStatus>(
      `/api/upload/platforms/${encodeURIComponent(platform)}/credentials`,
      { method: 'DELETE' },
    ),

  checkUploadAccount: (platform: string) =>
    request<UploadAccount>(
      `/api/upload/platforms/${encodeURIComponent(platform)}/check`,
      { method: 'POST' },
    ),

  uploadBrowserStatus: (platform: string) =>
    request<{ open: boolean; channel: string; profile: string; pages: string[] }>(
      `/api/upload/platforms/${encodeURIComponent(platform)}/browser`,
    ),

  closeUploadBrowser: (platform: string) =>
    request<{ open: boolean }>(
      `/api/upload/platforms/${encodeURIComponent(platform)}/browser/close`,
      { method: 'POST' },
    ),

  uploadFolders: () => request<UploadFolder[]>('/api/upload/folders'),

  uploadImages: (folder: string, excludeCensored: boolean) =>
    request<UploadImageList>(
      `/api/upload/images?folder=${encodeURIComponent(folder)}&excludeCensored=${excludeCensored ? 'true' : 'false'}`,
    ),

  uploadImageUrl: (path: string, size = 320, version = '') =>
    `/api/upload/image?path=${encodeURIComponent(path)}&size=${size}&v=${encodeURIComponent(version)}`,

  startUpload: (options: UploadStartOptions) =>
    request<Job>('/api/upload/jobs', {
      method: 'POST',
      body: JSON.stringify(options),
    }),
}
