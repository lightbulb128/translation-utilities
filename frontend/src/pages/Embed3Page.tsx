import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  type Embed3Border,
  type Embed3ExportStatus,
  type Embed3Font,
  type Embed3ImportResult,
  type Embed3ImportChoice,
  type Embed3SelectionSource,
  type Embed3PageDoc,
  type Embed3SelectionOp,
  type Embed3SelectionPreview,
  type Embed3TextLayer,
  type Embed3WorkspaceInfo,
  type InpaintModelId,
  type InpaintModelOption,
  type Job,
} from '../api'
import { ConfirmOverwrite } from '../components/ConfirmOverwrite'
import { ConfirmAction } from '../components/ConfirmAction'
import { Embed3Canvas, type Embed3Tool } from '../components/Embed3Canvas'
import { Embed3Filmstrip } from '../components/Embed3Filmstrip'
import { Embed3Landing } from '../components/Embed3Landing'
import { Embed3ImportPreview } from '../components/Embed3ImportPreview'
import { Embed3LayersPanel, RASTER_LAYER_ID, RASTER_OPACITY_STEPS } from '../components/Embed3LayersPanel'
import { Embed3Sidebar } from '../components/Embed3Sidebar'
import type { TextStyleValues } from '../components/Embed3StyleFields'
import { Embed3TopBar } from '../components/Embed3TopBar'
import { JobBar } from '../components/JobBar'
import { Toasts } from '../components/Toasts'
import { resolvePageIdFromUrl, setPageIdInUrl } from '../lib/router'
import { useStore } from '../store'

const AUTOSAVE_DELAY = 700
const AUTO_RENDER_DELAY = 300
const JOB_POLL = 500
const HISTORY_LIMIT = 60
const STYLE_KEY = 'embed3-text-style'

type TextStyle = TextStyleValues

type History = { past: Embed3PageDoc[]; future: Embed3PageDoc[] }

const RENDER_FIELDS = new Set<keyof Embed3TextLayer>([
  'text',
  'fontId',
  'fontSize',
  'color',
  'vertical',
  'rotation',
  'features',
  'lineHeight',
  'letterSpacing',
  'borders',
])

function cloneDoc(document: Embed3PageDoc): Embed3PageDoc {
  return JSON.parse(JSON.stringify(document)) as Embed3PageDoc
}

function styleOf(layer: Embed3TextLayer): TextStyle {
  return {
    fontId: layer.fontId,
    fontSize: layer.fontSize,
    color: layer.color,
    vertical: layer.vertical,
    rotation: layer.rotation,
    features: [...layer.features],
    lineHeight: layer.lineHeight,
    letterSpacing: layer.letterSpacing,
    borders: layer.borders.map((border) => ({ ...border })),
  }
}

function readStoredStyle(): TextStyle | null {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(STYLE_KEY) ?? 'null') as Partial<TextStyle> | null
    if (!parsed || typeof parsed !== 'object') return null
    return {
      fontId: typeof parsed.fontId === 'string' ? parsed.fontId : '',
      fontSize: Number(parsed.fontSize) || 64,
      color: typeof parsed.color === 'string' ? parsed.color : '#000000',
      vertical: parsed.vertical !== false,
      rotation: Number(parsed.rotation) || 0,
      features: Array.isArray(parsed.features) ? parsed.features.map(String) : [],
      lineHeight: Number(parsed.lineHeight) || 1.2,
      letterSpacing: Number(parsed.letterSpacing) || 0,
      borders: Array.isArray(parsed.borders)
        ? parsed.borders.map((border) => ({
            color: String((border as Embed3Border).color ?? '#ffffff'),
            width: Number((border as Embed3Border).width) || 0,
          }))
        : [],
    }
  } catch {
    return null
  }
}

function newTextId(): string {
  return `text-${Math.random().toString(16).slice(2, 10)}`
}

export function Embed3Page() {
  const notify = useStore((state) => state.notify)
  const [info, setInfo] = useState<Embed3WorkspaceInfo | null>(null)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [documents, setDocuments] = useState<Record<string, Embed3PageDoc>>({})
  const [dirtyIds, setDirtyIds] = useState<Record<string, boolean>>({})
  const [savingIds, setSavingIds] = useState<Record<string, boolean>>({})
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [tool, setTool] = useState<Embed3Tool>('select')
  const [fonts, setFonts] = useState<Embed3Font[]>([])
  const [lastStyle, setLastStyle] = useState<TextStyle | null>(() => readStoredStyle())
  const [tolerance, setTolerance] = useState(10)
  const [grow, setGrow] = useState(2)
  const [brushRadius, setBrushRadius] = useState(30)
  const [zoomScale, setZoomScale] = useState(1)
  const [zoomToken, setZoomToken] = useState(0)
  const [fillColor, setFillColor] = useState('#ffffff')
  const [useSample, setUseSample] = useState(true)
  const [fillMode, setFillMode] = useState<'color' | InpaintModelId>('color')
  const [fillSeed, setFillSeed] = useState(0)
  const [fillPrompt, setFillPrompt] = useState('')
  const [fillUpsamplePrompt, setFillUpsamplePrompt] = useState(false)
  const [fillFlatFill, setFillFlatFill] = useState(true)
  const [inpaintModels, setInpaintModels] = useState<InpaintModelOption[]>([])
  const [selectionPreview, setSelectionPreview] = useState<Embed3SelectionPreview | null>(null)
  const [selectionBusy, setSelectionBusy] = useState(false)
  const [temporarySelection, setTemporarySelection] = useState<{ pageId: string; source: Embed3SelectionSource } | null>(null)
  const temporarySelectionRef = useRef<typeof temporarySelection>(null)
  const [previewVersions, setPreviewVersions] = useState<Record<string, number>>({})
  const [annotations, setAnnotations] = useState<{ x: number; y: number; w: number; h: number }[]>([])
  const [showAnnotations, setShowAnnotations] = useState(false)
  const [showOriginal, setShowOriginal] = useState(false)
  const [renderingId, setRenderingId] = useState<string | null>(null)
  const [renderingAll, setRenderingAll] = useState(false)
  const [importing, setImporting] = useState(false)
  const [importPreview, setImportPreview] = useState<Embed3ImportResult | null>(null)
  const [removeTextsPageId, setRemoveTextsPageId] = useState<string | null>(null)
  const [mutationTick, setMutationTick] = useState(0)
  const [importOverwrite, setImportOverwrite] = useState(false)
  const [exportScope, setExportScope] = useState<'page' | 'all'>('page')
  const [exportStatus, setExportStatus] = useState<Embed3ExportStatus | null>(null)
  const [confirmExport, setConfirmExport] = useState<Embed3ExportStatus | null>(null)
  const [labelPlusBusy, setLabelPlusBusy] = useState(false)
  const [labelPlusPending, setLabelPlusPending] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [opening, setOpening] = useState(false)
  const [sourceEmpty, setSourceEmpty] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)
  const [historyTick, setHistoryTick] = useState(0)

  const docsRef = useRef<Record<string, Embed3PageDoc>>({})
  const revision = useRef<Record<string, number>>({})
  const historyRef = useRef<Record<string, History>>({})
  const chain = useRef<Promise<unknown>>(Promise.resolve())
  const renderingRef = useRef(false)
  const mutationRef = useRef(false)
  const selectionSeq = useRef(0)
  const renderFailures = useRef<Set<string>>(new Set())
  const fillsDirty = useRef(false)
  const opacityCommitAt = useRef(0)
  const fontStepAt = useRef(0)
  const currentIdRef = useRef<string | null>(null)
  const page = info?.pages.find((item) => item.id === currentId) ?? null
  const document = currentId ? documents[currentId] ?? null : null
  const activeSource = temporarySelection?.pageId === currentId ? temporarySelection.source : null
  const activeSelection = activeSource?.selection ?? document?.selection ?? []
  const index = info && currentId ? info.pages.findIndex((item) => item.id === currentId) : -1
  const dirty = currentId ? Boolean(dirtyIds[currentId]) : false
  const saving = currentId ? Boolean(savingIds[currentId]) : false
  const exportIdsKey =
    info && page
      ? `${exportScope === 'page' ? page.id : info.pages.map((item) => item.id).join(',')}|${saving ? 'saving' : 'idle'}`
      : ''
  const canUndo = Boolean(currentId && (historyRef.current[currentId]?.past.length ?? 0) > 0)
  const canRedo = Boolean(currentId && (historyRef.current[currentId]?.future.length ?? 0) > 0)

  useEffect(() => {
    currentIdRef.current = currentId
  }, [currentId])

  useEffect(() => {
    if (lastStyle) {
      try {
        window.localStorage.setItem(STYLE_KEY, JSON.stringify(lastStyle))
      } catch {
        /* private mode */
      }
    }
  }, [lastStyle])

  const setDocLocal = useCallback((pageId: string, next: Embed3PageDoc) => {
    docsRef.current = { ...docsRef.current, [pageId]: next }
    setDocuments(docsRef.current)
  }, [])

  const syncPageInfo = useCallback((pageId: string, next: Embed3PageDoc) => {
    setInfo((current) => {
      if (!current) return current
      return {
        ...current,
        pages: current.pages.map((item) =>
          item.id === pageId
            ? {
                ...item,
                hasDocument: true,
                fillCount: next.fills.length,
                textCount: next.texts.length,
                renderedCount: next.texts.filter(
                  (layer) => layer.text.trim() && layer.renderedKey && !layer.needRender,
                ).length,
              }
            : item,
        ),
      }
    })
  }, [])

  const enqueue = useCallback(<T,>(task: () => Promise<T>): Promise<T> => {
    const run = chain.current.then(task, task)
    chain.current = run.then(
      () => undefined,
      () => undefined,
    )
    return run
  }, [])

  const previewSelection = useCallback(
    async (pageId: string, selection: Embed3SelectionOp[]) => {
      if (currentIdRef.current !== pageId) return
      selection = temporarySelectionRef.current?.pageId === pageId
        ? temporarySelectionRef.current.source.selection : selection
      const sequence = ++selectionSeq.current
      if (!selection.length) {
        setSelectionPreview(null)
        setSelectionBusy(false)
        return
      }
      setSelectionBusy(true)
      try {
        const preview = await api.embed3Selection(pageId, selection)
        if (currentIdRef.current === pageId && sequence === selectionSeq.current) {
          setSelectionPreview(preview)
        }
      } catch (cause) {
        if (currentIdRef.current === pageId && sequence === selectionSeq.current) {
          setSelectionPreview(null)
          setPageError(cause instanceof Error ? cause.message : String(cause))
        }
      } finally {
        if (sequence === selectionSeq.current) setSelectionBusy(false)
      }
    },
    [],
  )

  const historyFor = useCallback((pageId: string): History => {
    const existing = historyRef.current[pageId]
    if (existing) return existing
    const created: History = { past: [], future: [] }
    historyRef.current[pageId] = created
    return created
  }, [])

  const clearTemporarySelection = useCallback(() => {
    temporarySelectionRef.current = null
    setTemporarySelection(null)
  }, [])

  const commit = useCallback(
    (pageId: string, updater: (document: Embed3PageDoc) => Embed3PageDoc, record = true) => {
      const current = docsRef.current[pageId]
      if (!current) return
      if (record) {
        const history = historyFor(pageId)
        history.past.push(cloneDoc(current))
        if (history.past.length > HISTORY_LIMIT) history.past.shift()
        history.future = []
        setHistoryTick((value) => value + 1)
      }
      const next = updater(cloneDoc(current))
      revision.current[pageId] = (revision.current[pageId] ?? 0) + 1
      setDocLocal(pageId, next)
      setDirtyIds((state) => ({ ...state, [pageId]: true }))
      syncPageInfo(pageId, next)
    },
    [historyFor, setDocLocal, syncPageInfo],
  )

  const savePage = useCallback(
    async (pageId: string, snapshot: Embed3PageDoc) => {
      const snapshotRevision = revision.current[pageId] ?? 0
      const fillsPending = fillsDirty.current
      setSavingIds((state) => ({ ...state, [pageId]: true }))
      try {
        const saved = await enqueue(() => api.saveEmbed3Page(snapshot))
        if ((revision.current[pageId] ?? 0) === snapshotRevision) {
          setDocLocal(pageId, saved)
          setDirtyIds((state) => ({ ...state, [pageId]: false }))
          syncPageInfo(pageId, saved)
          if (fillsPending) {
            fillsDirty.current = false
            setPreviewVersions((state) => ({ ...state, [pageId]: (state[pageId] ?? 0) + 1 }))
            void previewSelection(pageId, saved.selection)
          }
        }
      } catch (cause) {
        setPageError(cause instanceof Error ? cause.message : String(cause))
      } finally {
        setSavingIds((state) => ({ ...state, [pageId]: false }))
      }
    },
    [enqueue, previewSelection, setDocLocal, syncPageInfo],
  )

  const acceptWorkspace = useCallback((workspace: Embed3WorkspaceInfo) => {
    temporarySelectionRef.current = null
    setTemporarySelection(null)
    setInfo(workspace)
    docsRef.current = {}
    historyRef.current = {}
    fillsDirty.current = false
    renderFailures.current.clear()
    selectionSeq.current += 1
    setDocuments({})
    setDirtyIds({})
    setSavingIds({})
    setSelectedId(null)
    setSelectionPreview(null)
    setSelectionBusy(false)
    setPageError(null)
    setSourceEmpty(false)
    const pageId = resolvePageIdFromUrl(workspace.pages)
    setCurrentId(pageId)
    setPageIdInUrl(pageId)
  }, [])

  const loadWorkspace = useCallback(async () => {
    const workspace = await api.embed3Workspace()
    acceptWorkspace(workspace)
  }, [acceptWorkspace])

  useEffect(() => {
    let alive = true
    api
      .embed3Workspace()
      .then((workspace) => {
        if (alive) acceptWorkspace(workspace)
      })
      .catch((rootError: unknown) => {
        if (!alive) return
        if (rootError instanceof Error && rootError.message === '') {
          setSourceEmpty(true)
        } else if (!(rootError instanceof Error && rootError.message === 'no workspace is open')) {
          setError(rootError instanceof Error ? rootError.message : String(rootError))
        }
      })
    api
      .embed3Fonts()
      .then((result) => {
        if (!alive) return
        setFonts(result.fonts)
        setLastStyle((current) => {
          const existing = current ?? readStoredStyle()
          if (existing && result.fonts.some((font) => font.id === existing.fontId)) return existing
          const fallback = result.fonts[0]
          if (!fallback) return existing
          return {
            ...(existing ?? {
              fontSize: 64,
              color: '#000000',
              vertical: true,
              rotation: 0,
              features: [],
              lineHeight: 1.2,
              letterSpacing: 0,
              borders: [],
            }),
            fontId: fallback.id,
          }
        })
      })
      .catch((cause: Error) => alive && setError(cause.message))
    api
      .embed3Status()
      .then((status) => {
        if (alive && !status.fontReady) notify('error', status.message)
      })
      .catch(() => undefined)
    api
      .inpaintStatus()
      .then((status) => {
        if (alive) setInpaintModels(status.models)
      })
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [acceptWorkspace, notify])

  const selectPage = useCallback(
    (pageId: string) => {
      if (currentId && currentId !== pageId && dirtyIds[currentId]) {
        const snapshot = docsRef.current[currentId]
        if (snapshot) void savePage(currentId, snapshot)
      }
      setCurrentId(pageId)
      setPageIdInUrl(pageId)
    },
    [currentId, dirtyIds, savePage],
  )

  useEffect(() => {
    if (!currentId) return
    clearTemporarySelection()
    setSelectedId(null)
    setSelectionPreview(null)
    selectionSeq.current += 1
    setSelectionBusy(false)
    setPageError(null)
    const cached = docsRef.current[currentId]
    api
      .translatePage(currentId)
      .then((translateDocument) => setAnnotations(translateDocument.bubbles.map((bubble) => bubble.box)))
      .catch(() => setAnnotations([]))
    if (cached) {
      if (cached.selection.length) void previewSelection(currentId, cached.selection)
      return
    }
    let alive = true
    api
      .embed3Page(currentId)
      .then((loaded) => {
        if (!alive) return
        setDocLocal(currentId, loaded)
        syncPageInfo(currentId, loaded)
        if (loaded.selection.length) void previewSelection(currentId, loaded.selection)
      })
      .catch((cause: unknown) => {
        if (alive) setPageError(cause instanceof Error ? cause.message : String(cause))
      })
    return () => {
      alive = false
    }
  }, [clearTemporarySelection, currentId, previewSelection, setDocLocal, syncPageInfo])

  useEffect(() => {
    if (!currentId || !dirtyIds[currentId]) return
    if (renderingRef.current || mutationRef.current) return
    const timer = window.setTimeout(() => {
      const snapshot = docsRef.current[currentId]
      if (snapshot) void savePage(currentId, snapshot)
    }, AUTOSAVE_DELAY)
    return () => window.clearTimeout(timer)
  }, [currentId, documents, dirtyIds, mutationTick, renderingId, savePage])

  const runRender = useCallback(
    async (ids: string[]) => {
      const pageId = currentIdRef.current
      if (!pageId || !ids.length || renderingRef.current) return
      const snapshot = docsRef.current[pageId]
      if (!snapshot) return
      renderingRef.current = true
      setRenderingId(ids.length === 1 ? ids[0] : null)
      setRenderingAll(ids.length > 1)
      try {
        const snapshotRevision = revision.current[pageId] ?? 0
        const saved = await enqueue(() => api.saveEmbed3Page(snapshot))
        if ((revision.current[pageId] ?? 0) !== snapshotRevision) return
        setDocLocal(pageId, saved)
        setDirtyIds((state) => ({ ...state, [pageId]: false }))
        let latest = saved
        for (const layerId of ids) {
          try {
            const layer = await enqueue(() => api.embed3RenderText(pageId, layerId))
            if ((revision.current[pageId] ?? 0) !== snapshotRevision) break
            renderFailures.current.delete(`${pageId}:${layerId}`)
            latest = {
              ...latest,
              texts: latest.texts.map((item) => (item.id === layerId ? layer : item)),
            }
            setDocLocal(pageId, latest)
          } catch (cause) {
            renderFailures.current.add(`${pageId}:${layerId}`)
            notify('error', cause instanceof Error ? cause.message : String(cause))
          }
        }
        syncPageInfo(pageId, latest)
      } catch (cause) {
        setPageError(cause instanceof Error ? cause.message : String(cause))
      } finally {
        renderingRef.current = false
        setRenderingId(null)
        setRenderingAll(false)
      }
    },
    [enqueue, notify, setDocLocal, syncPageInfo],
  )

  useEffect(() => {
    if (!currentId || !document) return
    const ids = document.texts
      .filter(
        (layer) =>
          layer.needRender &&
          layer.text.trim() &&
          !renderFailures.current.has(`${currentId}:${layer.id}`),
      )
      .map((layer) => layer.id)
    if (!ids.length || renderingRef.current) return
    const timer = window.setTimeout(() => void runRender(ids), AUTO_RENDER_DELAY)
    return () => window.clearTimeout(timer)
  }, [document, currentId, renderingId, runRender])

  const effectiveStyle = useCallback((): TextStyleValues => {
    const base = lastStyle ?? {
      fontId: '',
      fontSize: Math.max(16, Math.round((page?.height ?? 4000) * 0.012)),
      color: '#000000',
      vertical: true,
      rotation: 0,
      features: [],
      lineHeight: 1.2,
      letterSpacing: 0,
      borders: [],
    }
    const fontId = base.fontId || fonts[0]?.id || ''
    const font = fonts.find((item) => item.id === fontId)
    return {
      ...base,
      fontId,
      features: base.features.filter((tag) => !font || font.features.includes(tag)),
      borders: base.borders.map((border) => ({ ...border })),
    }
  }, [fonts, lastStyle, page?.height])

  const changeDefaultStyle = useCallback(
    (patch: Partial<TextStyleValues>) => {
      setLastStyle((current) => ({ ...(current ?? effectiveStyle()), ...patch }))
    },
    [effectiveStyle],
  )

  const addSelection = useCallback(
    (op: Embed3SelectionOp) => {
      if (!currentId) return
      const base = temporarySelectionRef.current?.pageId === currentId
        ? temporarySelectionRef.current.source.selection
        : docsRef.current[currentId]?.selection ?? []
      const next = [...base, op]
      clearTemporarySelection()
      setSelectedId(null)
      commit(currentId, (current) => ({
        ...current,
        selection: next,
      }))
      void previewSelection(currentId, next)
    },
    [clearTemporarySelection, commit, currentId, previewSelection],
  )

  const selectSelectionSource = useCallback((source: Embed3SelectionSource | null) => {
    if (!currentId) return
    if (source) {
      const next = { pageId: currentId, source }
      temporarySelectionRef.current = next
      setTemporarySelection(next)
    } else {
      clearTemporarySelection()
    }
    setSelectedId(null)
    void previewSelection(currentId, source?.selection ?? docsRef.current[currentId]?.selection ?? [])
  }, [clearTemporarySelection, currentId, previewSelection])

  const copyToUserSelection = useCallback(() => {
    const temporary = temporarySelectionRef.current
    if (!currentId || temporary?.pageId !== currentId) return
    const selection = temporary.source.selection
    clearTemporarySelection()
    commit(currentId, (current) => ({ ...current, selection }))
    void previewSelection(currentId, selection)
  }, [clearTemporarySelection, commit, currentId, previewSelection])

  const deselect = useCallback(() => {
    if (!currentId) return
    selectionSeq.current += 1
    if (temporarySelectionRef.current?.pageId === currentId) {
      const next = { pageId: currentId, source: { id: 'none', kind: 'box' as const, name: 'No selection', selection: [] } }
      temporarySelectionRef.current = next
      setTemporarySelection(next)
    } else {
      commit(currentId, (current) => ({ ...current, selection: [] }))
    }
    setSelectionPreview(null)
    setSelectionBusy(false)
  }, [commit, currentId])

  const runJob = useCallback(async (starter: () => Promise<Job>) => {
    let started: Job
    try {
      started = await starter()
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
      return null
    }
    setJob(started)
    const finished = await new Promise<Job>((resolve) => {
      const timer = window.setInterval(async () => {
        try {
          const latest = await api.job(started.id)
          setJob(latest)
          if (['done', 'error', 'cancelled'].includes(latest.status)) {
            window.clearInterval(timer)
            resolve(latest)
          }
        } catch {
          window.clearInterval(timer)
          resolve(started)
        }
      }, JOB_POLL)
    })
    if (finished.status === 'error') notify('error', finished.errors[0] ?? 'job failed')
    return finished
  }, [notify])

  const fillSelection = useCallback(async () => {
    const pageId = currentId
    const current = pageId ? docsRef.current[pageId] : null
    if (!pageId || !current) return
    const temporary = temporarySelectionRef.current?.pageId === pageId
      ? temporarySelectionRef.current.source : null
    const selection = temporary?.selection ?? current.selection
    if (!selection.length) {
      notify('info', 'Create a selection first.')
      return
    }
    const history = historyFor(pageId)
    history.past.push(cloneDoc(current))
    if (history.past.length > HISTORY_LIMIT) history.past.shift()
    history.future = []
    setHistoryTick((value) => value + 1)
    const snapshotRevision = revision.current[pageId] ?? 0
    const modelFill = fillMode !== 'color'
    mutationRef.current = true
    setSelectionBusy(true)
    try {
      await enqueue(() => api.saveEmbed3Page(current))
      if (modelFill) {
        const finished = await runJob(() => api.embed3FillModel(pageId, {
          model: fillMode,
          selection,
          preserveSelection: Boolean(temporary),
          seed: fillSeed,
          prompt: fillPrompt,
          upsamplePrompt: fillMode === 'flux3' && fillUpsamplePrompt,
          flatFill: fillFlatFill,
        }))
        if (finished?.status !== 'done') return
        const saved = await enqueue(() => api.embed3Page(pageId))
        revision.current[pageId] = (revision.current[pageId] ?? 0) + 1
        const latest = docsRef.current[pageId]
        if ((revision.current[pageId] ?? 0) - 1 === snapshotRevision || !latest) {
          setDocLocal(pageId, saved)
          setDirtyIds((state) => ({ ...state, [pageId]: false }))
          syncPageInfo(pageId, saved)
          void previewSelection(pageId, saved.selection)
        } else {
          // Text typed while the model ran: keep it and take only the pixels.
          const merged = { ...latest, fills: saved.fills }
          setDocLocal(pageId, merged)
          syncPageInfo(pageId, merged)
          void previewSelection(pageId, merged.selection)
        }
        setPreviewVersions((state) => ({ ...state, [pageId]: (state[pageId] ?? 0) + 1 }))
        return
      }
      const color = useSample ? 'sample' : fillColor
      const filled = await enqueue(() => api.embed3Fill(pageId, color, selection, Boolean(temporary)))
      revision.current[pageId] = (revision.current[pageId] ?? 0) + 1
      const latest = docsRef.current[pageId]
      if ((revision.current[pageId] ?? 0) - 1 === snapshotRevision || !latest) {
        setDocLocal(pageId, filled)
        setDirtyIds((state) => ({ ...state, [pageId]: false }))
        syncPageInfo(pageId, filled)
        void previewSelection(pageId, filled.selection)
      } else {
        // A text edit landed while the fill was running; keep it and take only the pixels.
        const merged = { ...latest, fills: filled.fills }
        setDocLocal(pageId, merged)
        syncPageInfo(pageId, merged)
        void previewSelection(pageId, merged.selection)
      }
      setPreviewVersions((state) => ({ ...state, [pageId]: (state[pageId] ?? 0) + 1 }))
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      mutationRef.current = false
      setMutationTick((value) => value + 1)
      setSelectionBusy(false)
    }
  }, [
    enqueue,
    fillColor,
    fillMode,
    fillSeed,
    fillPrompt,
    fillUpsamplePrompt,
    fillFlatFill,
    historyFor,
    notify,
    previewSelection,
    runJob,
    setDocLocal,
    syncPageInfo,
    useSample,
    currentId,
  ])

  const eraseStroke = useCallback(async (points: { x: number; y: number }[], radius: number) => {
    const pageId = currentId
    const current = pageId ? docsRef.current[pageId] : null
    if (!pageId || !current || !points.length) return
    if (job && ['queued', 'running'].includes(job.status)) {
      notify('info', 'Wait for the running job to finish before erasing.')
      return
    }
    const history = historyFor(pageId)
    history.past.push(cloneDoc(current))
    if (history.past.length > HISTORY_LIMIT) history.past.shift()
    history.future = []
    setHistoryTick((value) => value + 1)
    const snapshotRevision = revision.current[pageId] ?? 0
    mutationRef.current = true
    try {
      await enqueue(() => api.saveEmbed3Page(current))
      const erased = await enqueue(() => api.embed3Erase(pageId, points, radius))
      revision.current[pageId] = (revision.current[pageId] ?? 0) + 1
      const latest = docsRef.current[pageId]
      if ((revision.current[pageId] ?? 0) - 1 === snapshotRevision || !latest) {
        setDocLocal(pageId, erased)
        setDirtyIds((state) => ({ ...state, [pageId]: false }))
        syncPageInfo(pageId, erased)
        void previewSelection(pageId, erased.selection)
      } else {
        // Keep text typed while the stroke was saving; take only the fill log.
        const merged = { ...latest, fills: erased.fills }
        setDocLocal(pageId, merged)
        syncPageInfo(pageId, merged)
        void previewSelection(pageId, merged.selection)
      }
      setPreviewVersions((state) => ({ ...state, [pageId]: (state[pageId] ?? 0) + 1 }))
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      mutationRef.current = false
      setMutationTick((value) => value + 1)
    }
  }, [currentId, enqueue, historyFor, job, notify, previewSelection, setDocLocal, syncPageInfo])

  const changeText = useCallback(
    (layerId: string, patch: Partial<Embed3TextLayer>, record = true) => {
      if (!currentId) return
      const current = docsRef.current[currentId]
      if (!current) return
      const existing = current.texts.find((layer) => layer.id === layerId)
      if (!existing) return
      renderFailures.current.delete(`${currentId}:${layerId}`)
      const nextLayer: Embed3TextLayer = { ...existing, ...patch }
      if (Object.keys(patch).some((key) => RENDER_FIELDS.has(key as keyof Embed3TextLayer))) {
        nextLayer.needRender = true
      }
      setLastStyle(styleOf(nextLayer))
      commit(currentId, (documentState) => ({
        ...documentState,
        texts: documentState.texts.map((layer) => (layer.id === layerId ? nextLayer : layer)),
      }), record)
    },
    [commit, currentId],
  )

  // Hotkey font stepping: 6 px increments snapped to multiples of 6; one history
  // entry per held-key burst.
  const stepFontSize = useCallback(
    (layer: Embed3TextLayer, direction: number) => {
      const size = direction > 0
        ? Math.ceil((layer.fontSize + 0.001) / 6) * 6
        : Math.floor((layer.fontSize - 0.001) / 6) * 6
      const next = Math.max(6, size)
      if (Math.abs(next - layer.fontSize) < 0.001) return
      const now = Date.now()
      const record = now - fontStepAt.current > 800
      fontStepAt.current = now
      changeText(layer.id, { fontSize: next }, record)
    },
    [changeText],
  )

  const moveText = useCallback(
    (layerId: string, anchorX: number, y: number) => {
      if (!currentId) return
      commit(currentId, (documentState) => ({
        ...documentState,
        texts: documentState.texts.map((layer) =>
          layer.id === layerId ? { ...layer, anchorX: Math.round(anchorX), y: Math.round(y) } : layer,
        ),
      }))
    },
    [commit, currentId],
  )

  const addTextAt = useCallback(
    (x: number, y: number) => {
      if (!currentId) return
      const style = effectiveStyle()
      if (!style.fontId) {
        notify('error', 'No font is available; add fonts to .fonts/.')
        return
      }
      const layer: Embed3TextLayer = {
        id: newTextId(),
        name: '',
        visible: true,
        accepted: false,
        opacity: 1,
        anchorX: Math.round(x),
        y: Math.round(y),
        anchorOffsetX: null,
        anchorOffsetY: null,
        text: '文字',
        fontId: style.fontId,
        fontSize: style.fontSize,
        color: style.color,
        vertical: style.vertical,
        rotation: style.rotation,
        features: style.features,
        lineHeight: style.lineHeight,
        letterSpacing: style.letterSpacing,
        borders: style.borders,
        bubbleId: null,
        renderedKey: '',
        w: Math.max(24, Math.round(style.fontSize * 1.4)),
        h: Math.max(24, Math.round(style.fontSize * 1.8)),
        needRender: true,
      }
      commit(currentId, (documentState) => ({
        ...documentState,
        texts: [...documentState.texts, layer],
      }))
      setSelectedId(layer.id)
      setTool('select')
      void runRender([layer.id])
    },
    [commit, currentId, effectiveStyle, notify, runRender],
  )

  const addTextCentered = useCallback(() => {
    if (!page) return
    addTextAt(page.width * 0.5, page.height * 0.18)
  }, [addTextAt, page])

  const deleteSelected = useCallback(() => {
    if (!currentId || !selectedId || selectedId === RASTER_LAYER_ID) return
    const current = docsRef.current[currentId]
    if (current?.texts.find((layer) => layer.id === selectedId)?.selections?.some(
      (source) => source.id === temporarySelectionRef.current?.source.id,
    )) {
      clearTemporarySelection()
      void previewSelection(currentId, current.selection)
    }
    commit(currentId, (documentState) => ({
      ...documentState,
      texts: documentState.texts.filter((layer) => layer.id !== selectedId),
    }))
    setSelectedId(null)
  }, [clearTemporarySelection, commit, currentId, previewSelection, selectedId])

  const removeAllTexts = useCallback(() => {
    const pageId = removeTextsPageId
    setRemoveTextsPageId(null)
    if (!pageId || !docsRef.current[pageId]?.texts.length) return
    clearTemporarySelection()
    void previewSelection(pageId, docsRef.current[pageId].selection)
    commit(pageId, (current) => ({ ...current, texts: [] }))
    if (currentId === pageId) {
      setSelectedId((id) => id === RASTER_LAYER_ID ? id : null)
    }
  }, [clearTemporarySelection, commit, currentId, previewSelection, removeTextsPageId])

  const changeRasterOpacity = useCallback(
    (value: number) => {
      if (!currentId) return
      const level = Math.max(0, Math.min(1, value))
      const existing = docsRef.current[currentId]
      if (!existing || Math.abs(existing.rasterOpacity - level) < 1e-6) return
      // A drag fires per pixel; record one history entry per gesture.
      const now = Date.now()
      const record = now - opacityCommitAt.current > 800
      opacityCommitAt.current = now
      fillsDirty.current = true
      commit(currentId, (documentState) => ({ ...documentState, rasterOpacity: level }), record)
    },
    [commit, currentId],
  )

  const cycleRasterOpacity = useCallback(() => {
    if (!currentId) return
    const current = docsRef.current[currentId]
    if (!current) return
    const index = RASTER_OPACITY_STEPS.findIndex(
      (step) => Math.abs(step - current.rasterOpacity) < 0.02,
    )
    changeRasterOpacity(RASTER_OPACITY_STEPS[(index + 1) % RASTER_OPACITY_STEPS.length])
  }, [changeRasterOpacity, currentId])

  const toggleVisible = useCallback(
    (layerId: string) => {
      if (!currentId) return
      commit(currentId, (documentState) => ({
        ...documentState,
        texts: documentState.texts.map((layer) =>
          layer.id === layerId ? { ...layer, visible: !layer.visible } : layer,
        ),
      }))
    },
    [commit, currentId],
  )

  const moveLayer = useCallback(
    (layerId: string, delta: number) => {
      if (!currentId) return
      commit(currentId, (documentState) => {
        const index = documentState.texts.findIndex((layer) => layer.id === layerId)
        const target = index + delta
        if (index < 0 || target < 0 || target >= documentState.texts.length) return documentState
        const texts = [...documentState.texts]
        const [layer] = texts.splice(index, 1)
        texts.splice(target, 0, layer)
        return { ...documentState, texts }
      })
    },
    [commit, currentId],
  )

  const undo = useCallback(() => {
    if (!currentId) return
    const history = historyFor(currentId)
    const current = docsRef.current[currentId]
    if (!current || !history.past.length) return
    clearTemporarySelection()
    history.future.push(cloneDoc(current))
    const previous = history.past.pop()!
    const fillsChanged =
      JSON.stringify(previous.fills) !== JSON.stringify(current.fills) ||
      Math.abs(previous.rasterOpacity - current.rasterOpacity) > 1e-6
    if (fillsChanged) fillsDirty.current = true
    revision.current[currentId] = (revision.current[currentId] ?? 0) + 1
    setDocLocal(currentId, previous)
    setDirtyIds((state) => ({ ...state, [currentId]: true }))
    syncPageInfo(currentId, previous)
    setSelectedId((id) => (id && previous.texts.some((layer) => layer.id === id) ? id : null))
    if (!fillsChanged) void previewSelection(currentId, previous.selection)
    setHistoryTick((value) => value + 1)
  }, [clearTemporarySelection, currentId, historyFor, previewSelection, setDocLocal, syncPageInfo])

  const redo = useCallback(() => {
    if (!currentId) return
    const history = historyFor(currentId)
    const current = docsRef.current[currentId]
    if (!current || !history.future.length) return
    clearTemporarySelection()
    history.past.push(cloneDoc(current))
    const next = history.future.pop()!
    const fillsChanged =
      JSON.stringify(next.fills) !== JSON.stringify(current.fills) ||
      Math.abs(next.rasterOpacity - current.rasterOpacity) > 1e-6
    if (fillsChanged) fillsDirty.current = true
    revision.current[currentId] = (revision.current[currentId] ?? 0) + 1
    setDocLocal(currentId, next)
    setDirtyIds((state) => ({ ...state, [currentId]: true }))
    syncPageInfo(currentId, next)
    setSelectedId((id) => (id && next.texts.some((layer) => layer.id === id) ? id : null))
    if (!fillsChanged) void previewSelection(currentId, next.selection)
    setHistoryTick((value) => value + 1)
  }, [clearTemporarySelection, currentId, historyFor, previewSelection, setDocLocal, syncPageInfo])

  const importTexts = useCallback(async () => {
    if (!currentId) return
    const style = effectiveStyle()
    if (!style.fontId) {
      notify('error', 'No font is available; add fonts to .fonts/.')
      return
    }
    const snapshot = docsRef.current[currentId]
    if (!snapshot) return
    const pageId = currentId
    mutationRef.current = true
    setImporting(true)
    let previewOpened = false
    try {
      const saved = await enqueue(() => api.saveEmbed3Page(snapshot))
      setDocLocal(pageId, saved)
      setDirtyIds((state) => ({ ...state, [pageId]: false }))
      if (fillsDirty.current) {
        fillsDirty.current = false
        setPreviewVersions((state) => ({ ...state, [pageId]: (state[pageId] ?? 0) + 1 }))
      }
      const result: Embed3ImportResult = await enqueue(() =>
        api.embed3ImportTexts(pageId, {
          fontId: style.fontId,
          lineHeight: style.lineHeight,
          overwrite: importOverwrite,
          preview: true,
        }),
      )
      const touched = result.created.length + result.updated.length
      if (touched) {
        setImportPreview(result)
        previewOpened = true
      } else {
        notify('info', 'No new translated bubbles to import.')
      }
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      mutationRef.current = previewOpened
      setMutationTick((value) => value + 1)
      setImporting(false)
    }
  }, [
    currentId,
    effectiveStyle,
    enqueue,
    importOverwrite,
    notify,
    setDocLocal,
  ])

  const cancelImport = useCallback(() => {
    setImportPreview(null)
    mutationRef.current = false
    setMutationTick((value) => value + 1)
  }, [])

  const applyImport = useCallback(async (choices: Embed3ImportChoice[], removeRaster: boolean) => {
    if (!importPreview) return
    const pageId = importPreview.document.pageId
    const before = docsRef.current[pageId]
    setImporting(true)
    try {
      const result = await enqueue(() =>
        api.embed3ApplyImport(pageId, importPreview.token, choices, removeRaster))
      clearTemporarySelection()
      if (before) {
        const history = historyFor(pageId)
        history.past.push(cloneDoc(before))
        if (history.past.length > HISTORY_LIMIT) history.past.shift()
        history.future = []
        setHistoryTick((value) => value + 1)
      }
      revision.current[pageId] = (revision.current[pageId] ?? 0) + 1
      setDocLocal(pageId, result.document)
      setDirtyIds((state) => ({ ...state, [pageId]: false }))
      syncPageInfo(pageId, result.document)
      setSelectedId([...result.created, ...result.updated].at(-1) ?? null)
      setPreviewVersions((state) => ({ ...state, [pageId]: (state[pageId] ?? 0) + 1 }))
      void previewSelection(pageId, result.document.selection)
      notify('info', `Imported ${result.created.length} new and re-laid out ${result.updated.length} text layer(s).`)
      cancelImport()
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      setImporting(false)
    }
  }, [cancelImport, clearTemporarySelection, enqueue, historyFor, importPreview, notify, previewSelection, setDocLocal, syncPageInfo])

  const toggleAccepted = useCallback((id: string) => {
    if (!currentId) return
    commit(currentId, (documentState) => ({
      ...documentState,
      texts: documentState.texts.map((layer) =>
        layer.id === id ? { ...layer, accepted: !layer.accepted } : layer,
      ),
    }))
  }, [commit, currentId])

  const changeFill = useCallback((fillId: string, remove: boolean) => {
    if (!currentId) return
    fillsDirty.current = true
    commit(currentId, (current) => ({
      ...current,
      fills: remove
        ? current.fills.filter((fill) => fill.id !== fillId)
        : current.fills.map((fill) => fill.id === fillId ? { ...fill, visible: fill.visible === false } : fill),
    }))
  }, [commit, currentId])

  const flushDirty = useCallback(async () => {
    for (const [id, value] of Object.entries(dirtyIds)) {
      if (!value) continue
      const snapshot = docsRef.current[id]
      if (snapshot) await savePage(id, snapshot)
    }
    // A save may already be in flight; wait for the queue before exporting.
    await chain.current.catch(() => undefined)
  }, [dirtyIds, savePage])

  const startExport = useCallback(
    async (overwrite: boolean) => {
      if (!info || !page) return
      setConfirmExport(null)
      const ids = exportScope === 'page' ? [page.id] : info.pages.map((item) => item.id)
      await flushDirty()
      const finished = await runJob(() => api.embed3Export(ids, overwrite))
      if (finished?.status === 'done') {
        api
          .embed3ExportStatus(ids)
          .then(setExportStatus)
          .catch(() => undefined)
        api
          .embed3Workspace()
          .then((workspace) => {
            setInfo((current) =>
              current ? { ...current, pages: workspace.pages } : workspace,
            )
          })
          .catch(() => undefined)
      }
    },
    [exportScope, flushDirty, info, page, runJob],
  )

  const exportNow = useCallback(async () => {
    if (!info || !page) return
    const ids = exportScope === 'page' ? [page.id] : info.pages.map((item) => item.id)
    try {
      const state = await api.embed3ExportStatus(ids)
      if (state.existing > 0) {
        setConfirmExport(state)
        return
      }
      await startExport(false)
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    }
  }, [exportScope, info, notify, page, startExport])

  const exportLabelPlus = useCallback(async (overwrite: boolean) => {
    setLabelPlusPending(null)
    setLabelPlusBusy(true)
    try {
      await flushDirty()
      const result = await api.embed3LabelPlus(overwrite)
      notify('info', `Exported ${result.labels} unaccepted label(s) from ${result.pages} page(s)`)
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      setLabelPlusBusy(false)
    }
  }, [flushDirty, notify])

  const requestLabelPlus = useCallback(async () => {
    setLabelPlusBusy(true)
    try {
      await flushDirty()
      const status = await api.embed3LabelPlusStatus()
      if (status.exists) setLabelPlusPending(status.path)
      else await exportLabelPlus(false)
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      setLabelPlusBusy(false)
    }
  }, [exportLabelPlus, flushDirty, notify])

  useEffect(() => {
    if (!info || !page) return
    const ids = exportScope === 'page' ? [page.id] : info.pages.map((item) => item.id)
    let alive = true
    api
      .embed3ExportStatus(ids)
      .then((value) => alive && setExportStatus(value))
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [exportIdsKey])

  const nudge = useCallback(
    (dx: number, dy: number) => {
      if (!currentId || !selectedId || selectedId === RASTER_LAYER_ID) return
      commit(currentId, (documentState) => ({
        ...documentState,
        texts: documentState.texts.map((layer) =>
          layer.id === selectedId
            ? { ...layer, anchorX: layer.anchorX + dx, y: layer.y + dy }
            : layer,
        ),
      }))
    },
    [commit, currentId, selectedId],
  )

  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      if (Object.values(dirtyIds).some(Boolean)) {
        event.preventDefault()
        event.returnValue = ''
      }
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [dirtyIds])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (importing || importPreview || removeTextsPageId) return
      const target = event.target as HTMLElement | null
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
      const mod = event.ctrlKey || event.metaKey
      if (mod && event.key.toLowerCase() === 'z') {
        event.preventDefault()
        if (event.shiftKey) redo()
        else undo()
        return
      }
      if (mod && event.key.toLowerCase() === 'y') {
        event.preventDefault()
        redo()
        return
      }
      if ((event.key === 'Delete' || event.key === 'Backspace') && selectedId) {
        event.preventDefault()
        deleteSelected()
        return
      }
      if (event.key === 'Escape') {
        setSelectedId(null)
        return
      }
      if (event.key === 'ArrowLeft' && selectedId && document) {
        event.preventDefault()
        nudge(-(event.shiftKey ? 10 : 1), 0)
        return
      }
      if (event.key === 'ArrowRight' && selectedId && document) {
        event.preventDefault()
        nudge(event.shiftKey ? 10 : 1, 0)
        return
      }
      if (event.key === 'ArrowUp' && selectedId && document) {
        event.preventDefault()
        nudge(0, -(event.shiftKey ? 10 : 1))
        return
      }
      if (event.key === 'ArrowDown' && selectedId && document) {
        event.preventDefault()
        nudge(0, event.shiftKey ? 10 : 1)
        return
      }
      const plain = !mod && !event.altKey
      const selectedLayer = document?.texts.find((layer) => layer.id === selectedId) ?? null
      if (plain && selectedLayer) {
        if (event.key === 'z' || event.key === 'Z') {
          event.preventDefault()
          changeText(selectedLayer.id, { vertical: !selectedLayer.vertical })
          return
        }
        if (event.key === '+' || event.key === '=') {
          event.preventDefault()
          stepFontSize(selectedLayer, 1)
          return
        }
        if (event.key === '-' || event.key === '_') {
          event.preventDefault()
          stepFontSize(selectedLayer, -1)
          return
        }
      }
      if (plain) {
        if (event.key === 'a' || event.key === 'A') {
          setTool('select')
          return
        }
        if (event.key === 'd' || event.key === 'D') {
          // Deselect the focused object first; a second press clears the mask selection.
          if (selectedId) setSelectedId(null)
          else deselect()
          return
        }
        if (event.key === 'm' || event.key === 'M') {
          setTool('rect')
          return
        }
        if (event.key === 'w' || event.key === 'W') {
          setTool('bubble')
          return
        }
        if (event.key === 't' || event.key === 'T') {
          setTool('text')
          return
        }
        if (event.key === 'e' || event.key === 'E') {
          setTool('erase')
          return
        }
        if (event.key === '0') {
          event.preventDefault()
          setZoomScale(1)
          setZoomToken((token) => token + 1)
          return
        }
        if (event.key === 'l' || event.key === 'L') {
          cycleRasterOpacity()
          return
        }
      }
      // Digits remain aliases for the tool buttons.
      if (event.key === '1') setTool('select')
      if (event.key === '2') setTool('bubble')
      if (event.key === '3') setTool('rect')
      if (event.key === '4') setTool('text')
      if (event.key === '5') setTool('erase')
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [
    changeText,
    cycleRasterOpacity,
    deleteSelected,
    deselect,
    document,
    importing,
    importPreview,
    nudge,
    redo,
    removeTextsPageId,
    selectedId,
    stepFontSize,
    undo,
  ])

  const pickFolder = async () => {
    setOpening(true)
    setError(null)
    try {
      await flushDirty()
      const result = await api.pickFolder()
      if (result.path) {
        await api.openWorkspace(result.path)
        await loadWorkspace()
      }
    } catch (pickError) {
      setError(pickError instanceof Error ? pickError.message : String(pickError))
    } finally {
      setOpening(false)
    }
  }

  const openPath = async (path: string) => {
    setOpening(true)
    setError(null)
    try {
      await flushDirty()
      await api.openWorkspace(path)
      await loadWorkspace()
    } catch (openError) {
      setError(openError instanceof Error ? openError.message : String(openError))
    } finally {
      setOpening(false)
    }
  }

  if (!info) {
    return (
      <Embed3Landing
        busy={opening}
        error={error ?? (sourceEmpty ? 'This workspace has no raw/ images.' : pageError)}
        onPickFolder={() => void pickFolder()}
        onOpenPath={(path) => void openPath(path)}
      />
    )
  }

  return (
    <div className="flex h-full flex-col bg-ink-950">
      {page && (
        <Embed3TopBar
          info={info}
          page={page}
          index={index}
          tool={tool}
          showOriginal={showOriginal}
          showAnnotations={showAnnotations}
          dirty={dirty}
          saving={saving}
          canUndo={canUndo}
          canRedo={canRedo}
          renderingAll={renderingAll}
          job={job}
          onTool={setTool}
          onToggleOriginal={() => setShowOriginal((value) => !value)}
          onToggleAnnotations={() => setShowAnnotations((value) => !value)}
          onUndo={undo}
          onRedo={redo}
          onRenderAll={() => {
            if (!currentId || !document) return
            for (const layer of document.texts) {
              renderFailures.current.delete(`${currentId}:${layer.id}`)
            }
            const ids = document.texts
              .filter((layer) => layer.text.trim() && (layer.needRender || !layer.renderedKey))
              .map((layer) => layer.id)
            if (!ids.length) {
              notify('info', 'All text layers are up to date.')
              return
            }
            void runRender(ids)
          }}
          onPrev={() => index > 0 && selectPage(info.pages[index - 1].id)}
          onNext={() => index >= 0 && index < info.pages.length - 1 && selectPage(info.pages[index + 1].id)}
          onOpenFolder={() => void pickFolder()}
        />
      )}

      <JobBar
        job={job}
        keepResult
        onCancel={() => {
          if (job) void api.cancelJob(job.id)
        }}
        onDismiss={() => setJob(null)}
      />

      <div className="flex min-h-0 flex-1">
        {page && document && (
          <Embed3LayersPanel
            page={page}
            doc={document}
            selectedId={selectedId}
            busy={saving || Boolean(renderingId) || renderingAll || importing}
            importOverwrite={importOverwrite}
            exportScope={exportScope}
            exportStatus={exportStatus}
            onSelect={setSelectedId}
            onToggleVisible={toggleVisible}
            onMoveLayer={moveLayer}
            onRasterOpacity={changeRasterOpacity}
            onNewText={addTextCentered}
            onRemoveAllTexts={() => setRemoveTextsPageId(currentId)}
            onImport={() => void importTexts()}
            onImportOverwrite={setImportOverwrite}
            onToggleFill={(id) => changeFill(id, false)}
            onDeleteFill={(id) => changeFill(id, true)}
            activeSelectionId={activeSource?.id ?? 'user'}
            onSelectSource={selectSelectionSource}
            onCopySelection={copyToUserSelection}
            onExportScope={setExportScope}
            onExport={() => void exportNow()}
            onExportLabelPlus={() => void requestLabelPlus()}
            labelPlusBusy={labelPlusBusy}
          />
        )}

        {page && document ? (
          <div className="relative min-w-0 flex-1">
            <Embed3Canvas
              page={page}
              doc={document}
              previewVersion={previewVersions[page.id] ?? 0}
              showOriginal={showOriginal}
              showAnnotations={showAnnotations}
              annotations={annotations}
              selectionUrl={selectionPreview?.url ?? null}
              rasterOverlayUrl={tool === 'erase'
                ? api.embed3RasterOverlayUrl(
                    page.id,
                    'hi',
                    previewVersions[page.id] ?? 0,
                    `${page.sourceVersion}:${document.rasterVersion}`,
                  )
                : null}
              tool={tool}
              brushRadius={brushRadius}
              zoomScale={zoomScale}
              zoomToken={zoomToken}
              selectedId={selectedId}
              onSelect={setSelectedId}
              onMoveText={moveText}
              onToggleAccepted={toggleAccepted}
              onBubbleSelect={(x, y, subtract) =>
                addSelection({
                  kind: 'bubble',
                  x,
                  y,
                  w: 1,
                  h: 1,
                  tolerance,
                  grow,
                  subtract,
                })
              }
              onRectSelect={(x, y, w, h, subtract) =>
                addSelection({
                  kind: 'rect',
                  x,
                  y,
                  w,
                  h,
                  tolerance,
                  grow,
                  subtract,
                })
              }
              onPlaceText={addTextAt}
              onEraseStroke={(points, radius) => void eraseStroke(points, radius)}
            />
            {(error || pageError) && (
              <div className="absolute left-3 right-3 top-3 rounded border border-red-500/40 bg-red-500/10 px-3 py-2 text-[11px] text-red-200 light:text-red-700">
                <button
                  type="button"
                  onClick={() => {
                    setError(null)
                    setPageError(null)
                  }}
                  className="float-right text-red-300 light:text-red-700 hover:text-ink-0"
                >
                  ×
                </button>
                {error ?? pageError}
              </div>
            )}
          </div>
        ) : (
          <div className="grid min-w-0 flex-1 place-items-center text-[12px] text-ink-500">
            {pageError ?? 'Loading page…'}
          </div>
        )}

        {page && document && (
          <Embed3Sidebar
            doc={{ ...document, selection: activeSelection }}
            selectedId={selectedId}
            fonts={fonts}
            defaultStyle={effectiveStyle()}
            selectionPreview={selectionPreview}
            selectionBusy={selectionBusy}
            tool={tool}
            brushRadius={brushRadius}
            tolerance={tolerance}
            grow={grow}
            fillColor={fillColor}
            useSample={useSample}
            fillMode={fillMode}
            fillSeed={fillSeed}
            fillPrompt={fillPrompt}
            fillUpsamplePrompt={fillUpsamplePrompt}
            fillFlatFill={fillFlatFill}
            fillBusy={Boolean(job && ['queued', 'running'].includes(job.status))}
            models={inpaintModels}
            busy={saving || Boolean(renderingId) || renderingAll || importing}
            textBusy={importing}
            renderingId={renderingId}
            onTolerance={setTolerance}
            onGrow={setGrow}
            onBrushRadius={setBrushRadius}
            onFillColor={setFillColor}
            onUseSample={setUseSample}
            onFillMode={setFillMode}
            onFillSeed={setFillSeed}
            onFillPrompt={setFillPrompt}
            onFillUpsamplePrompt={setFillUpsamplePrompt}
            onFillFlatFill={setFillFlatFill}
            onFill={() => void fillSelection()}
            onDeselect={deselect}
            onRasterOpacity={changeRasterOpacity}
            onDelete={deleteSelected}
            onChangeText={changeText}
            onChangeDefaultStyle={changeDefaultStyle}
          />
        )}
      </div>

      {info.pages.length > 1 && currentId && (
        <Embed3Filmstrip
          pages={info.pages}
          currentId={currentId}
          onSelect={(id) => {
            selectPage(id)
          }}
        />
      )}

      {confirmExport && (
        <ConfirmOverwrite
          dir={confirmExport.dir}
          existing={confirmExport.existing}
          total={confirmExport.total}
          samples={confirmExport.samples}
          busy={Boolean(job && ['queued', 'running'].includes(job.status))}
          onCancel={() => setConfirmExport(null)}
          onConfirm={() => void startExport(true)}
        />
      )}

      {labelPlusPending && (
        <ConfirmAction
          title="Replace existing LabelPlus export?"
          message={
            <>
              <span className="break-all font-mono">{labelPlusPending}</span> already exists. Replacing it
              overwrites the previous export.
            </>
          }
          confirmLabel="Replace"
          onCancel={() => setLabelPlusPending(null)}
          onConfirm={() => void exportLabelPlus(true)}
        />
      )}

      {removeTextsPageId && (
        <ConfirmAction
          title="Remove all text layers?"
          message={`Remove all ${documents[removeTextsPageId]?.texts.length ?? 0} text layer(s) from page ${removeTextsPageId}? Raster edits, selections and translation data are kept. You can undo this action.`}
          confirmLabel="Remove all text layers"
          onCancel={() => setRemoveTextsPageId(null)}
          onConfirm={removeAllTexts}
        />
      )}
      {importing && !importPreview && (
        <div role="status" className="fixed inset-0 z-50 grid place-items-center bg-black/60 text-sm text-ink-100">
          Preparing smart import…
        </div>
      )}
      {importPreview && (
        <Embed3ImportPreview result={importPreview} busy={importing}
          onCancel={cancelImport}
          onApply={(choices, removeRaster) => void applyImport(choices, removeRaster)} />
      )}

      <Toasts />
      <span className="hidden">{historyTick}</span>
    </div>
  )
}
