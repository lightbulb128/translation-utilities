import { useCallback, useEffect, useRef, useState } from 'react'
import type {
  Job,
  LLMStatus,
  TranslateBubble,
  TranslatePageDoc,
  TranslatePrompts,
  TranslateWorkspaceInfo,
  VisionStatus,
} from '../api'
import { api } from '../api'
import { BubbleCanvas } from '../components/BubbleCanvas'
import { ConfirmAction } from '../components/ConfirmAction'
import { JobBar } from '../components/JobBar'
import { PromptDialog } from '../components/PromptDialog'
import { Toasts } from '../components/Toasts'
import { TranslateFilmstrip } from '../components/TranslateFilmstrip'
import { TranslateInspector } from '../components/TranslateInspector'
import { TranslateLanding } from '../components/TranslateLanding'
import { TranslateLeftPanel } from '../components/TranslateLeftPanel'
import { TranslateTopBar } from '../components/TranslateTopBar'
import { resolvePageIdFromUrl, setPageIdInUrl } from '../lib/router'
import { useStore } from '../store'

const AUTOSAVE_DELAY = 700

const PROMPT_STORAGE = {
  translation: 'translate.prompt.translation',
  ocr: 'translate.prompt.ocr',
} as const

function readStoredPrompt(kind: 'translation' | 'ocr'): string {
  try {
    return localStorage.getItem(PROMPT_STORAGE[kind]) ?? ''
  } catch {
    return ''
  }
}

function storePrompt(kind: 'translation' | 'ocr', value: string): void {
  try {
    if (value) localStorage.setItem(PROMPT_STORAGE[kind], value)
    else localStorage.removeItem(PROMPT_STORAGE[kind])
  } catch {
    // Storage can be unavailable (private mode); the prompt still applies this session.
  }
}

type PendingConfirm = {
  title: string
  message: string
  confirmLabel: string
  confirm: () => void
}

export function TranslatePage() {
  const [info, setInfo] = useState<TranslateWorkspaceInfo | null>(null)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [documents, setDocuments] = useState<Record<string, TranslatePageDoc>>({})
  const [dirtyIds, setDirtyIds] = useState<Record<string, boolean>>({})
  const [savingIds, setSavingIds] = useState<Record<string, boolean>>({})
  const [workSummary, setWorkSummary] = useState('')
  const [workContextDirty, setWorkContextDirty] = useState(false)
  const [savingWorkContext, setSavingWorkContext] = useState(false)
  const [contextPages, setContextPages] = useState(3)
  const [llm, setLlm] = useState<LLMStatus | null>(null)
  const [vision, setVision] = useState<VisionStatus | null>(null)
  const [selectedModelId, setSelectedModelId] = useState('')
  const [detectorId, setDetectorId] = useState('koharu-layout-rfdetr-seg-2xl-1152')
  const [ocrModelId, setOcrModelId] = useState('baberu-ocr')
  const [testingLLM, setTestingLLM] = useState(false)
  const [reloadingLLM, setReloadingLLM] = useState(false)
  const [testMessage, setTestMessage] = useState<string | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [lastJobAction, setLastJobAction] = useState<'detect' | 'ocr' | 'translate' | null>(null)
  const [lastFillEmpty, setLastFillEmpty] = useState(false)
  const [ocrTargetId, setOcrTargetId] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [opening, setOpening] = useState(false)
  const [sourceEmpty, setSourceEmpty] = useState(false)
  const [workspaceRoot, setWorkspaceRoot] = useState('')
  const [pageError, setPageError] = useState<string | null>(null)
  const [confirmAction, setConfirmAction] = useState<PendingConfirm | null>(null)
  const [promptDefaults, setPromptDefaults] = useState<TranslatePrompts | null>(null)
  const [translationPrompt, setTranslationPrompt] = useState(() => readStoredPrompt('translation'))
  const [ocrPrompt, setOcrPrompt] = useState(() => readStoredPrompt('ocr'))
  const [promptEditor, setPromptEditor] = useState<'translation' | 'ocr' | null>(null)
  const notify = useStore((state) => state.notify)
  const revision = useRef<Record<string, number>>({})
  const workContextRevision = useRef(0)

  const page = info?.pages.find((item) => item.id === currentId) ?? null
  const document = currentId ? documents[currentId] ?? null : null
  const effectiveOcrPrompt = ocrPrompt || promptDefaults?.ocr || ''
  const effectiveTranslationPrompt = translationPrompt || promptDefaults?.translation || ''
  const loadingDoc = Boolean(currentId && !document && !pageError)
  const index = info && currentId ? info.pages.findIndex((item) => item.id === currentId) : -1
  const dirty = currentId ? Boolean(dirtyIds[currentId]) : false
  const saving = currentId ? Boolean(savingIds[currentId]) : false
  const busyBubbleId =
    job?.kind === 'translate-ocr' && ['queued', 'running'].includes(job.status) ? ocrTargetId : null
  const hasAiDetection = Boolean(
    document && (document.detected || document.bubbles.some((bubble) => bubble.origin === 'ai')),
  )
  const hasTranslations = Boolean(
    document && document.bubbles.some((bubble) => bubble.translation.trim() !== ''),
  )
  const hasOcrText = Boolean(document?.bubbles.some((bubble) => bubble.text.trim() !== ''))
  const failedJobPages = job?.result?.failedPageIds
  const retryable = Array.isArray(failedJobPages) && failedJobPages.length > 0

  const selectPage = useCallback((id: string) => {
    setCurrentId(id)
    setPageIdInUrl(id)
    setSelectedId(null)
    setPageError(null)
  }, [])

  const acceptWorkspace = useCallback((workspaceInfo: TranslateWorkspaceInfo) => {
    setInfo(workspaceInfo)
    setWorkspaceRoot(workspaceInfo.root)
    setSourceEmpty(false)
    setPageError(null)
    setDocuments({})
    setDirtyIds({})
    setWorkSummary(workspaceInfo.workContext.summary)
    setWorkContextDirty(false)
    const currentPageId = resolvePageIdFromUrl(workspaceInfo.pages)
    setCurrentId(currentPageId)
    setPageIdInUrl(currentPageId)
    setSelectedId(null)
  }, [])

  const loadPages = useCallback(async () => {
    const workspaceInfo = await api.translateWorkspace()
    acceptWorkspace(workspaceInfo)
  }, [acceptWorkspace])

  useEffect(() => {
    let alive = true
    api
      .translateWorkspace()
      .then((workspaceInfo) => {
        if (alive) acceptWorkspace(workspaceInfo)
      })
      .catch((error: unknown) => {
        if (!alive) return
        if (error instanceof Error && error.message === '') {
          setSourceEmpty(true)
          void api.workspace().then((workspaceInfo) => {
            if (alive) setWorkspaceRoot(workspaceInfo.root)
          }).catch((rootError: unknown) => {
            if (alive) setPageError(rootError instanceof Error ? rootError.message : String(rootError))
          })
        } else if (!(error instanceof Error && error.message === 'no workspace is open')) {
          setPageError(error instanceof Error ? error.message : String(error))
        }
      })
    return () => {
      alive = false
    }
  }, [acceptWorkspace])

  useEffect(() => {
    let alive = true
    api.llmStatus()
      .then((status) => {
        if (alive) {
          setLlm(status)
          setSelectedModelId((current) =>
            status.models.some((model) => model.id === current)
              ? current
              : status.defaultModelId ?? status.models[0]?.id ?? '',
          )
        }
      })
      .catch((error: unknown) => {
        if (alive) setPageError(error instanceof Error ? error.message : String(error))
      })
    return () => {
      alive = false
    }
  }, [])

  useEffect(() => {
    let alive = true
    api.visionStatus()
      .then((status) => {
        if (!alive) return
        setVision(status)
        setDetectorId((current) =>
          status.detectors.some((option) => option.id === current)
            ? current
            : status.detectors.find((option) => option.available)?.id ?? '',
        )
        setOcrModelId((current) =>
          status.ocrModels.some((option) => option.id === current)
            ? current
            : status.ocrModels.find((option) => option.available)?.id ?? '',
        )
      })
      .catch((error: unknown) => {
        if (alive) setPageError(error instanceof Error ? error.message : String(error))
      })
    return () => {
      alive = false
    }
  }, [])

  useEffect(() => {
    let alive = true
    api
      .translatePrompts()
      .then((prompts) => {
        if (alive) setPromptDefaults(prompts)
      })
      // Auxiliary: operations still use the backend defaults when this prefetch fails.
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [])

  useEffect(() => {
    if (!currentId || document) return
    let alive = true
    api
      .translatePage(currentId)
      .then((pageDocument) => {
        if (alive) setDocuments((current) => ({ ...current, [currentId]: pageDocument }))
      })
      .catch((error: unknown) => {
        if (alive) setPageError(error instanceof Error ? error.message || 'Could not load page annotations.' : String(error))
      })
    return () => {
      alive = false
    }
  }, [currentId, document])

  const updateDocument = useCallback(
    (id: string, patch: Partial<TranslatePageDoc>) => {
      setDocuments((current) => {
        const pageDocument = current[id]
        if (!pageDocument) return current
        return {
          ...current,
          [id]: {
            ...pageDocument,
            ...patch,
            ...(patch.summary !== undefined ? { summaryEdited: true } : {}),
          },
        }
      })
      revision.current[id] = (revision.current[id] ?? 0) + 1
      setDirtyIds((current) => ({ ...current, [id]: true }))
      setPageError(null)
    },
    [],
  )

  const updateWorkSummary = useCallback((summary: string) => {
    setWorkSummary(summary)
    workContextRevision.current += 1
    setWorkContextDirty(true)
    setPageError(null)
  }, [])

  const updateBubble = useCallback(
    (id: string, bubbleId: string, patch: Partial<TranslateBubble>) => {
      const current = documents[id]
      if (!current) return
      const sourceEdited =
        patch.box !== undefined ||
        patch.kind !== undefined ||
        patch.direction !== undefined ||
        patch.text !== undefined
      const nextPatch = {
        ...patch,
        ...(patch.translation !== undefined && patch.translationLocked === undefined
          ? { translationLocked: true }
          : {}),
        ...(sourceEdited ? { origin: 'human' as const, edited: true } : {}),
      }
      updateDocument(id, {
        bubbles: current.bubbles.map((bubble) =>
          bubble.id === bubbleId ? { ...bubble, ...nextPatch } : bubble,
        ),
      })
    },
    [documents, updateDocument],
  )

  const addBubble = useCallback(
    (box: TranslateBubble['box']) => {
      if (!currentId || !document) return
      const order = document.bubbles.reduce((max, bubble) => Math.max(max, bubble.order), -1) + 1
      const bubble: TranslateBubble = {
        id: crypto.randomUUID(),
        box,
        kind: 'inside_bubble',
        direction: 'unknown',
        order,
        text: '',
        translation: '',
        translationLocked: true,
        origin: 'human',
        edited: false,
      }
      updateDocument(currentId, { bubbles: [...document.bubbles, bubble] })
      setSelectedId(bubble.id)
    },
    [currentId, document, updateDocument],
  )

  const addBubbleAtCenter = useCallback(() => {
    if (!page) return
    const w = Math.min(420, page.width)
    const h = Math.min(300, page.height)
    addBubble({
      x: Math.round((page.width - w) / 2),
      y: Math.round((page.height - h) / 2),
      w,
      h,
    })
  }, [addBubble, page])

  const deleteSelected = useCallback((bubbleId = selectedId) => {
    if (!currentId || !document || !bubbleId) return
    const bubbles = document.bubbles
      .filter((bubble) => bubble.id !== bubbleId)
      .sort((a, b) => a.order - b.order)
      .map((bubble, order) => ({ ...bubble, order }))
    updateDocument(currentId, {
      bubbles,
    })
    setSelectedId(null)
  }, [currentId, document, selectedId, updateDocument])

  const moveBubble = useCallback(
    (bubbleId: string, delta: number) => {
      if (!currentId || !document) return
      const ordered = [...document.bubbles].sort((a, b) => a.order - b.order)
      const index = ordered.findIndex((bubble) => bubble.id === bubbleId)
      const target = index + delta
      if (index < 0 || target < 0 || target >= ordered.length) return
      ;[ordered[index], ordered[target]] = [ordered[target], ordered[index]]
      updateDocument(currentId, {
        bubbles: ordered.map((bubble, order) => ({ ...bubble, order, edited: true, origin: 'human' })),
      })
    },
    [currentId, document, updateDocument],
  )

  useEffect(() => {
    const timers: number[] = []
    for (const [id, isDirty] of Object.entries(dirtyIds)) {
      const pageDocument = documents[id]
      if (!isDirty || !pageDocument) continue
      timers.push(
        window.setTimeout(() => {
          const savedRevision = revision.current[id] ?? 0
          setSavingIds((current) => ({ ...current, [id]: true }))
          api
            .saveTranslatePage(pageDocument)
            .then(() => {
              setPageError(null)
              setInfo((current) =>
                current
                  ? {
                      ...current,
                      pages: current.pages.map((item) =>
                        item.id === id
                          ? {
                              ...item,
                              hasDocument: true,
                              bubbleCount: pageDocument.bubbles.length,
                              translatedCount: pageDocument.bubbles.filter((bubble) => bubble.translation).length,
                              detected: pageDocument.detected,
                              staleSource: pageDocument.sourceVersion !== item.sourceVersion,
                              lastError: pageDocument.lastError,
                            }
                          : item,
                      ),
                    }
                  : current,
              )
              if ((revision.current[id] ?? 0) === savedRevision) {
                setDirtyIds((current) => {
                  const next = { ...current }
                  delete next[id]
                  return next
                })
              }
            })
            .catch((error: unknown) => {
              setPageError(error instanceof Error ? error.message || 'Could not save page annotations.' : String(error))
            })
            .finally(() => {
              setSavingIds((current) => {
                const next = { ...current }
                delete next[id]
                return next
              })
            })
        }, AUTOSAVE_DELAY),
      )
    }
    return () => timers.forEach((timer) => window.clearTimeout(timer))
  }, [dirtyIds, documents])

  useEffect(() => {
    if (!workContextDirty) return
    const timer = window.setTimeout(() => {
      const savedRevision = workContextRevision.current
      setSavingWorkContext(true)
      api
        .saveTranslateWorkContext({ summary: workSummary })
        .then(() => {
          setPageError(null)
          if (workContextRevision.current === savedRevision) setWorkContextDirty(false)
        })
        .catch((error: unknown) => {
          setPageError(error instanceof Error ? error.message || 'Could not save work context.' : String(error))
        })
        .finally(() => setSavingWorkContext(false))
    }, AUTOSAVE_DELAY)
    return () => window.clearTimeout(timer)
  }, [workContextDirty, workSummary])

  const movePage = useCallback(
    (delta: number) => {
      if (!info || index < 0) return null
      const next = info.pages[index + delta]
      if (!next) return null
      selectPage(next.id)
      return next.id
    },
    [index, info, selectPage],
  )

  const flushDirty = useCallback(async () => {
    const pending = Object.entries(dirtyIds)
      .filter(([id, isDirty]) => isDirty && documents[id])
      .map(([id]) => api.saveTranslatePage(documents[id]))
    if (workContextDirty) pending.push(api.saveTranslateWorkContext({ summary: workSummary }))
    await Promise.all(pending)
  }, [dirtyIds, documents, workContextDirty, workSummary])

  const refreshAnnotations = useCallback(async (pageIds: string[]) => {
    const workspaceInfo = await api.translateWorkspace()
    const updated = await Promise.all(
      pageIds.map(async (id) => [id, await api.translatePage(id)] as const),
    )
    setInfo(workspaceInfo)
    setDocuments((current) => ({ ...current, ...Object.fromEntries(updated) }))
  }, [])

  const startOperation = useCallback(
    async (
      operation: 'detect' | 'translate' | 'ocr',
      pageIds: string[],
      bubbleId?: string,
      fillEmpty = false,
    ) => {
      if (!pageIds.length || (job && (job.status === 'queued' || job.status === 'running'))) return
      if ((operation === 'detect' && detectorId === 'llm') || (operation === 'ocr' && ocrModelId === 'llm')) {
        if (!selectedModelId) {
          setPageError('Select a models.json profile before starting this AI operation.')
          return
        }
      }
      if (operation === 'translate' && !selectedModelId) {
        setPageError('Select a model from models.json before starting a translation.')
        return
      }
      setPageError(null)
      setTestMessage(null)
      try {
        await flushDirty()
        setLastJobAction(operation)
        setLastFillEmpty(fillEmpty)
        if (operation === 'ocr' && bubbleId) setOcrTargetId(bubbleId)
        else if (operation === 'ocr') setOcrTargetId(null)
        const started =
          operation === 'detect'
            ? await api.detectPages(pageIds, detectorId, selectedModelId, false)
            : operation === 'translate'
              ? await api.runTranslation(pageIds, contextPages, selectedModelId, false, fillEmpty, translationPrompt)
              : bubbleId
                ? await api.reocrBubble(pageIds[0], bubbleId, ocrModelId, selectedModelId, ocrPrompt)
                : await api.ocrPages(pageIds, ocrModelId, selectedModelId, fillEmpty, ocrPrompt)
        setJob(started)
      } catch (error) {
        setPageError(error instanceof Error ? error.message : String(error))
      }
    },
    [contextPages, detectorId, flushDirty, job, ocrModelId, ocrPrompt, selectedModelId, translationPrompt],
  )

  const runOperation = useCallback(
    (
      operation: 'detect' | 'translate' | 'ocr',
      pageIds: string[],
      bubbleId?: string,
      fillEmpty = false,
    ) => {
      if (!pageIds.length || (job && (job.status === 'queued' || job.status === 'running'))) return
      if (!fillEmpty) {
        const single = pageIds.length === 1
        const targetId = pageIds[0]
        const targetDocument = single ? documents[targetId] ?? null : null
        const targetPage = info?.pages.find((item) => item.id === targetId) ?? null
        if (operation === 'detect') {
          if (single) {
            const annotated = targetDocument
              ? Boolean(targetDocument.detected || targetDocument.bubbles.length || targetDocument.summary.trim())
              : Boolean(targetPage?.detected || targetPage?.bubbleCount)
            if (annotated) {
              setConfirmAction({
                title: 'Detect this page again?',
                message:
                  'This page already has text regions or a page summary. Detection replaces AI-generated regions and their translations; regions and summaries you edited are kept.',
                confirmLabel: 'Detect anyway',
                confirm: () => {
                  setConfirmAction(null)
                  void startOperation('detect', pageIds)
                },
              })
              return
            }
          } else {
            const pages = (info?.pages ?? []).filter((item) => pageIds.includes(item.id))
            const annotated = pages.filter((item) => item.detected || item.bubbleCount > 0)
            if (annotated.length) {
              setConfirmAction({
                title: 'Detect every page again?',
                message: `${annotated.length} of ${pages.length} page(s) already have text regions. Detection re-creates AI regions on all ${pages.length} page(s); regions you added or edited are kept.`,
                confirmLabel: 'Detect all pages',
                confirm: () => {
                  setConfirmAction(null)
                  void startOperation('detect', pageIds)
                },
              })
              return
            }
          }
        }
        if (operation === 'ocr' && bubbleId) {
          const targetBubble = targetDocument?.bubbles.find((bubble) => bubble.id === bubbleId) ?? null
          if (targetBubble && targetBubble.text.trim() !== '') {
            setConfirmAction({
              title: 'Read this region again?',
              message: `This region already has original text. OCR replaces it with ${ocrModelId} output; no other region is touched.`,
              confirmLabel: 'Read again',
              confirm: () => {
                setConfirmAction(null)
                void startOperation('ocr', pageIds, bubbleId)
              },
            })
            return
          }
        }
        if (operation === 'ocr' && !bubbleId) {
          const read = single
            ? targetDocument
              ? targetDocument.bubbles.filter((bubble) => bubble.text.trim() !== '').length
              : targetPage?.ocrCount ?? 0
            : (info?.pages ?? [])
                .filter((item) => pageIds.includes(item.id))
                .reduce((total, item) => total + item.ocrCount, 0)
          if (read > 0) {
            setConfirmAction({
              title: single ? 'Read this page again?' : 'Read every page again?',
              message: `${read} region(s) already have text. OCR reads them again with ${ocrModelId}; text you typed or edited is kept.`,
              confirmLabel: 'Read anyway',
              confirm: () => {
                setConfirmAction(null)
                void startOperation('ocr', pageIds)
              },
            })
            return
          }
        }
        if (operation === 'translate') {
          const translated = single
            ? targetDocument
              ? targetDocument.bubbles.filter((bubble) => bubble.translation.trim() !== '').length
              : targetPage?.translatedCount ?? 0
            : (info?.pages ?? [])
                .filter((item) => pageIds.includes(item.id))
                .reduce((total, item) => total + item.translatedCount, 0)
          if (translated > 0) {
            setConfirmAction({
              title: single ? 'Translate this page again?' : 'Translate every page again?',
              message: `${translated} translated region(s) already exist. Unlocked regions are translated again; locked translations are kept.`,
              confirmLabel: 'Translate anyway',
              confirm: () => {
                setConfirmAction(null)
                void startOperation('translate', pageIds)
              },
            })
            return
          }
        }
      }
      void startOperation(operation, pageIds, bubbleId, fillEmpty)
    },
    [documents, info, job, ocrModelId, startOperation],
  )

  useEffect(() => {
    if (!job || !['queued', 'running'].includes(job.status)) return
    let alive = true
    let timer = 0
    const poll = async () => {
      try {
        const latest = await api.job(job.id)
        if (!alive) return
        setJob(latest)
        if (['done', 'error', 'cancelled'].includes(latest.status)) {
          const affected = latest.result?.pages
          if (Array.isArray(affected) && affected.every((id) => typeof id === 'string')) {
            await refreshAnnotations(affected)
          }
          if (latest.status === 'error') setPageError(latest.errors[0] ?? 'AI job failed.')
          return
        }
        timer = window.setTimeout(poll, 500)
      } catch (error) {
        if (!alive) return
        setPageError(error instanceof Error ? error.message : String(error))
        setJob((current) =>
          current ? { ...current, status: 'error', errors: ['Could not retrieve AI job status.'] } : current,
        )
      }
    }
    timer = window.setTimeout(poll, 250)
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [job, refreshAnnotations])

  const testLLM = useCallback(async () => {
    if (!selectedModelId) return
    setTestingLLM(true)
    setTestMessage(null)
    try {
      const result = await api.testLLM(selectedModelId)
      setTestMessage(`Connected to ${result.model} · ${result.inputTokens} input / ${result.outputTokens} output tokens`)
    } catch (error) {
      setTestMessage(error instanceof Error ? error.message : String(error))
    } finally {
      setTestingLLM(false)
    }
  }, [selectedModelId])

  const changeModel = useCallback((modelId: string) => {
    setSelectedModelId(modelId)
    setTestMessage(null)
  }, [])

  const reloadModels = useCallback(async () => {
    setReloadingLLM(true)
    setTestMessage(null)
    try {
      const [status, visionStatus] = await Promise.all([api.llmStatus(), api.visionStatus()])
      setLlm(status)
      setVision(visionStatus)
      setSelectedModelId((current) =>
        status.models.some((model) => model.id === current)
          ? current
          : status.defaultModelId ?? status.models[0]?.id ?? '',
      )
      setPageError(null)
      notify(
        'info',
        status.models.length
          ? `Reloaded models.json · ${status.models.length} model(s)`
          : 'models.json has no usable model profiles',
      )
    } catch (error) {
      notify('error', error instanceof Error ? error.message : String(error))
    } finally {
      setReloadingLLM(false)
    }
  }, [notify])

  const cancelJob = useCallback(async () => {
    if (!job || !['queued', 'running'].includes(job.status)) return
    try {
      setJob(await api.cancelJob(job.id))
    } catch (error) {
      setPageError(error instanceof Error ? error.message : String(error))
    }
  }, [job])

  const retryFailed = useCallback(() => {
    if (!job?.result || !Array.isArray(job.result.failedPageIds)) return
    const pageIds = job.result.failedPageIds.filter((id): id is string => typeof id === 'string')
    if (lastJobAction === 'detect') void startOperation('detect', pageIds)
    if (lastJobAction === 'ocr') void startOperation('ocr', pageIds, undefined, true)
    if (lastJobAction === 'translate') void startOperation('translate', pageIds, undefined, lastFillEmpty)
  }, [job, lastJobAction, lastFillEmpty, startOperation])

  const clearPageArtifacts = useCallback(
    async (kind: 'detection' | 'translation' | 'ocr') => {
      if (!currentId) return
      const pageId = currentId
      setConfirmAction(null)
      setPageError(null)
      try {
        await flushDirty()
        setDirtyIds((current) => {
          if (!current[pageId]) return current
          const next = { ...current }
          delete next[pageId]
          return next
        })
        if (kind === 'detection') await api.clearTranslateDetection(pageId)
        else if (kind === 'ocr') await api.clearTranslateOcr(pageId)
        else await api.clearTranslateTranslation(pageId)
        await refreshAnnotations([pageId])
      } catch (error) {
        setPageError(
          error instanceof Error ? error.message || 'Could not clear page annotations.' : String(error),
        )
      }
    },
    [currentId, flushDirty, refreshAnnotations],
  )

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (event.key === 'Escape') {
        // Open dialogs own Escape, and it still closes them.
        if (target?.closest('[role="dialog"]')) return
        if (!selectedId) return
        event.preventDefault()
        setSelectedId(null)
        return
      }
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
      const key = event.key.toLowerCase()
      if (key === 'q') {
        event.preventDefault()
        movePage(-1)
      } else if (key === 'e') {
        event.preventDefault()
        movePage(1)
      } else if ((event.key === 'Delete' || event.key === 'Backspace') && selectedId) {
        event.preventDefault()
        deleteSelected()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [deleteSelected, movePage, selectedId])

  const openPath = useCallback(async (path: string) => {
    if (!path.trim()) return
    setOpening(true)
    setPageError(null)
    setSourceEmpty(false)
    try {
      await flushDirty()
      setInfo(null)
      setDocuments({})
      setCurrentId(null)
      const workspace = await api.openWorkspace(path.trim())
      setWorkspaceRoot(workspace.root)
      await loadPages()
    } catch (error) {
      if (error instanceof Error && error.message === '') {
        setSourceEmpty(true)
        setWorkspaceRoot(path.trim())
      } else {
        setPageError(error instanceof Error ? error.message : String(error))
      }
    } finally {
      setOpening(false)
    }
  }, [flushDirty, loadPages])

  const pickFolder = useCallback(async () => {
    try {
      const { path } = await api.pickFolder()
      if (path) await openPath(path)
    } catch (error) {
      setPageError(error instanceof Error ? error.message : String(error))
    }
  }, [openPath])

  if (!info) {
    if (sourceEmpty) {
      return (
        <div className="grid h-full place-items-center bg-ink-950 p-8">
          <div className="max-w-[520px] rounded-xl border border-ink-800 bg-ink-900 p-6 text-center">
            <h1 className="text-sm font-semibold text-ink-0">No source pages</h1>
            <p className="mt-2 text-[12px] leading-relaxed text-ink-400">
              No usable page images were found. This step requires at least one supported image in raw/.
            </p>
            {workspaceRoot ? <p className="mt-2 break-all font-mono text-[10px] text-ink-600">{workspaceRoot}\\raw</p> : null}
            {pageError ? <p role="alert" className="mt-2 text-[10px] text-red-300 light:text-red-700">{pageError}</p> : null}
            <button
              type="button"
              onClick={pickFolder}
              disabled={opening}
              className="mt-4 rounded-md bg-accent-500 px-3 py-2 text-[11px] font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40"
            >
              {opening ? 'Opening…' : 'Choose another workspace'}
            </button>
          </div>
        </div>
      )
    }
    return (
      <div className="h-full">
        <TranslateLanding busy={opening} error={pageError} onPickFolder={pickFolder} onOpenPath={openPath} />
      </div>
    )
  }

  if (!page || !currentId) {
    return <div className="grid h-full place-items-center bg-ink-950 text-[12px] text-ink-500">No pages found.</div>
  }

  return (
    <div className="flex h-full flex-col bg-ink-950">
      <TranslateTopBar
        info={info}
        page={page}
        index={Math.max(index, 0)}
        saving={saving || savingWorkContext}
        dirty={dirty || workContextDirty}
        onOpenFolder={pickFolder}
        onPrev={() => movePage(-1)}
        onNext={() => movePage(1)}
      >
        <JobBar
          job={job}
          keepResult
          onCancel={cancelJob}
          onRetry={retryFailed}
          canRetry={retryable}
          onDismiss={() => setJob(null)}
        />
      </TranslateTopBar>
      <div className="flex min-h-0 flex-1">
        <TranslateLeftPanel
          page={page}
          document={document}
          workSummary={workSummary}
          workUsage={{
            inputTokens: info.workContext.inputTokens,
            outputTokens: info.workContext.outputTokens,
          }}
          llm={llm}
          vision={vision}
          selectedModelId={selectedModelId}
          detectorId={detectorId}
          ocrModelId={ocrModelId}
          job={job}
          contextPages={contextPages}
          testingLLM={testingLLM}
          reloadingLLM={reloadingLLM}
          testMessage={testMessage}
          saveError={pageError}
          onChangeWorkSummary={updateWorkSummary}
          onContextPagesChange={setContextPages}
          onTestLLM={testLLM}
          onReloadModels={() => void reloadModels()}
          onModelChange={changeModel}
          onDetectorChange={setDetectorId}
          onOcrModelChange={setOcrModelId}
          onDetectCurrent={() => currentId && runOperation('detect', [currentId])}
          onDetectAll={() => runOperation('detect', info.pages.map((item) => item.id))}
          onOcrRun={(scope, mode) =>
            runOperation(
              'ocr',
              scope === 'page' ? [currentId] : info.pages.map((item) => item.id),
              undefined,
              mode === 'empty',
            )
          }
          onTranslateRun={(scope, mode) =>
            runOperation(
              'translate',
              scope === 'page' ? [currentId] : info.pages.map((item) => item.id),
              undefined,
              mode === 'empty',
            )
          }
          ocrPrompt={effectiveOcrPrompt}
          translationPrompt={effectiveTranslationPrompt}
          onEditOcrPrompt={() => setPromptEditor('ocr')}
          onEditTranslationPrompt={() => setPromptEditor('translation')}
          canClearDetection={hasAiDetection}
          canClearTranslation={hasTranslations}
          canClearOcr={hasOcrText}
          onClearOcr={() =>
            setConfirmAction({
              title: 'Clear OCR text?',
              message:
                'Empties all original text on this page, including manually edited text. Boxes, translations and their locks are kept. OCR can then read the empty boxes again.',
              confirmLabel: 'Clear OCR text',
              confirm: () => void clearPageArtifacts('ocr'),
            })
          }
          onClearDetection={() =>
            setConfirmAction({
              title: 'Clear detection results?',
              message:
                'Removes AI-detected text regions, their translations and the detection metadata from this page. Regions you added or edited are kept, and so is a summary you edited.',
              confirmLabel: 'Clear detection',
              confirm: () => void clearPageArtifacts('detection'),
            })
          }
          onClearTranslation={() =>
            setConfirmAction({
              title: 'Clear translations?',
              message:
                'Empties every translation on this page and unlocks the regions so they can be translated again. Text boxes and source text are kept.',
              confirmLabel: 'Clear translations',
              confirm: () => void clearPageArtifacts('translation'),
            })
          }
          onChangeDocument={(patch) => updateDocument(currentId, patch)}
        />
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1">
            {document ? (
              <BubbleCanvas
                key={page.id}
                page={page}
                bubbles={document.bubbles}
                selectedId={selectedId}
                onSelect={setSelectedId}
                onAdd={addBubble}
                onChange={(id, patch) => updateBubble(currentId, id, patch)}
              />
            ) : (
              <div className="grid h-full place-items-center text-[12px] text-ink-500">
                {loadingDoc ? 'Loading page annotations…' : 'Waiting for page annotations…'}
              </div>
            )}
          </div>
          <TranslateFilmstrip pages={info.pages} currentId={currentId} onSelect={selectPage} />
        </div>
        <TranslateInspector
          pageId={currentId}
          document={document}
          busyBubbleId={busyBubbleId}
          selectedId={selectedId}
          onSelectBubble={setSelectedId}
          onReOCR={(bubbleId) => currentId && void runOperation('ocr', [currentId], bubbleId)}
          onChangeBubble={(id, patch) => updateBubble(currentId, id, patch)}
          onMoveBubble={moveBubble}
          onAddBubble={addBubbleAtCenter}
          onDeleteBubble={deleteSelected}
          onPreviousPage={() => movePage(-1)}
          onNextPage={() => movePage(1)}
        />
      </div>
      <Toasts />
      {promptEditor ? (
        <PromptDialog
          title={promptEditor === 'ocr' ? 'Vision LLM OCR prompt' : 'Translation prompt'}
          description={
            promptEditor === 'ocr'
              ? 'Sent with every Vision LLM OCR request, before the cropped text-region image. The output schema instruction is appended automatically.'
              : 'Sent before the work context and target regions on every translation request. Work context, page name and target regions are appended automatically.'
          }
          value={(promptEditor === 'ocr' ? ocrPrompt : translationPrompt) || promptDefaults?.[promptEditor] || ''}
          defaultValue={promptDefaults?.[promptEditor] ?? ''}
          onSave={(value) => {
            const fallback = (promptDefaults?.[promptEditor] ?? '').trim()
            const custom = value === fallback ? '' : value
            if (promptEditor === 'ocr') {
              setOcrPrompt(custom)
              storePrompt('ocr', custom)
            } else {
              setTranslationPrompt(custom)
              storePrompt('translation', custom)
            }
          }}
          onClose={() => setPromptEditor(null)}
        />
      ) : null}
      {confirmAction ? (
        <ConfirmAction
          title={confirmAction.title}
          message={confirmAction.message}
          confirmLabel={confirmAction.confirmLabel}
          onCancel={() => setConfirmAction(null)}
          onConfirm={confirmAction.confirm}
        />
      ) : null}
    </div>
  )
}
