import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  type EmbedBox,
  type EmbedExportStatus,
  type EmbedLayer,
  type EmbedPageDoc,
  type EmbedServiceStatus,
  type EmbedWorkspaceInfo,
  type Job,
} from '../api'
import { ConfirmOverwrite } from '../components/ConfirmOverwrite'
import { EmbedCanvas, type EmbedTool } from '../components/EmbedCanvas'
import { EmbedFilmstrip } from '../components/EmbedFilmstrip'
import { EmbedLanding } from '../components/EmbedLanding'
import { EmbedSidebar } from '../components/EmbedSidebar'
import { EmbedTopBar } from '../components/EmbedTopBar'
import { resolvePageIdFromUrl, setPageIdInUrl } from '../lib/router'

const AUTOSAVE_DELAY = 700
const JOB_POLL = 500

export function EmbedPage() {
  const [info, setInfo] = useState<EmbedWorkspaceInfo | null>(null)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [documents, setDocuments] = useState<Record<string, EmbedPageDoc>>({})
  const [dirtyIds, setDirtyIds] = useState<Record<string, boolean>>({})
  const [savingIds, setSavingIds] = useState<Record<string, boolean>>({})
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [tool, setTool] = useState<EmbedTool>('select')
  const [brushSize, setBrushSize] = useState(48)
  const [tint, setTint] = useState(true)
  const [pendingRegions, setPendingRegions] = useState<EmbedBox[]>([])
  const [status, setStatus] = useState<EmbedServiceStatus | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [exportFormat, setExportFormat] = useState<'psd' | 'png'>('psd')
  const [exportScope, setExportScope] = useState<'page' | 'all'>('page')
  const [exportStatus, setExportStatus] = useState<EmbedExportStatus | null>(null)
  const [confirmExport, setConfirmExport] = useState<EmbedExportStatus | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [opening, setOpening] = useState(false)
  const [sourceEmpty, setSourceEmpty] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pageError, setPageError] = useState<string | null>(null)
  const revision = useRef<Record<string, number>>({})
  const textAnchors = useRef<Record<string, number>>({})

  const page = info?.pages.find((item) => item.id === currentId) ?? null
  const document = currentId ? documents[currentId] ?? null : null
  const index = info && currentId ? info.pages.findIndex((item) => item.id === currentId) : -1
  const dirty = currentId ? Boolean(dirtyIds[currentId]) : false
  const saving = currentId ? Boolean(savingIds[currentId]) : false
  const layers = document?.layers ?? []

  const acceptWorkspace = useCallback((workspace: EmbedWorkspaceInfo) => {
    setInfo(workspace)
    setDocuments({})
    setDirtyIds({})
    setSelectedId(null)
    setPendingRegions([])
    setPageError(null)
    setSourceEmpty(false)
    const currentPageId = resolvePageIdFromUrl(workspace.pages)
    setCurrentId(currentPageId)
    setPageIdInUrl(currentPageId)
  }, [])

  const selectPage = useCallback((id: string) => {
    setCurrentId(id)
    setPageIdInUrl(id)
  }, [])

  const loadWorkspace = useCallback(async () => {
    const workspace = await api.embedWorkspace()
    acceptWorkspace(workspace)
  }, [acceptWorkspace])

  useEffect(() => {
    let alive = true
    api
      .embedWorkspace()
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
    api.embedStatus().then((value) => {
      if (alive) setStatus(value)
    }).catch(() => undefined)
    return () => {
      alive = false
    }
  }, [acceptWorkspace])

  useEffect(() => {
    if (!currentId || document) return
    let alive = true
    api
      .embedPage(currentId)
      .then((pageDocument) => {
        if (!alive) return
        setDocuments((current) => ({ ...current, [currentId]: pageDocument }))
      })
      .catch((rootError: unknown) => {
        if (!alive) return
        setPageError(rootError instanceof Error ? rootError.message : String(rootError))
      })
    return () => {
      alive = false
    }
  }, [currentId, document])

  useEffect(() => {
    if (!info || !page) return
    const ids = exportScope === 'page' ? [page.id] : info.pages.map((item) => item.id)
    let alive = true
    api
      .embedExportStatus(ids, exportFormat)
      .then((value) => {
        if (alive) setExportStatus(value)
      })
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [exportFormat, exportScope, info, page])

  const updateDocument = useCallback((id: string, updater: (document: EmbedPageDoc) => EmbedPageDoc) => {
    setDocuments((current) => {
      const existing = current[id]
      if (!existing) return current
      return { ...current, [id]: updater(existing) }
    })
    revision.current[id] = (revision.current[id] ?? 0) + 1
    setDirtyIds((current) => ({ ...current, [id]: true }))
    setPageError(null)
  }, [])

  const changeLayer = useCallback(
    (layerId: string, patch: Partial<EmbedLayer>) => {
      if (!currentId) return
      const existing = documents[currentId]?.layers.find((layer) => layer.id === layerId)
      if (existing?.kind === 'text' && ('text' in patch || 'fontSize' in patch || 'lineHeight' in patch || 'columnGap' in patch)) {
        textAnchors.current[layerId] = existing.x + existing.w
      }
      updateDocument(currentId, (pageDocument) => ({
        ...pageDocument,
        layers: pageDocument.layers.map((layer) =>
          layer.id === layerId ? ({ ...layer, ...patch } as EmbedLayer) : layer,
        ),
      }))
    },
    [currentId, documents, updateDocument],
  )

  const handleTextMetrics = useCallback(
    (layerId: string, width: number, height: number) => {
      if (!currentId) return
      const existing = documents[currentId]?.layers.find((layer) => layer.id === layerId)
      if (!existing || existing.kind !== 'text') return
      const anchor = textAnchors.current[layerId]
      const nextX = anchor === undefined ? existing.x : Math.max(0, Math.round(anchor - width))
      const widthChanged = Math.abs(existing.w - width) >= 1
      const heightChanged = Math.abs(existing.h - height) >= 1
      if (!widthChanged && !heightChanged && nextX === existing.x) {
        return
      }
      if (anchor !== undefined && widthChanged) delete textAnchors.current[layerId]
      updateDocument(currentId, (pageDocument) => ({
        ...pageDocument,
        layers: pageDocument.layers.map((layer) =>
          layer.id === layerId && layer.kind === 'text'
            ? { ...layer, x: nextX, w: Math.max(1, width), h: Math.max(1, height) }
            : layer,
        ),
      }))
    },
    [currentId, documents, updateDocument],
  )

  const commitMask = useCallback(
    async (layerId: string, mask: HTMLCanvasElement) => {
      if (!currentId) return
      const blob = await new Promise<Blob | null>((resolve) => mask.toBlob(resolve, 'image/png'))
      if (!blob) return
      try {
        const result = await api.saveEmbedMask(currentId, layerId, blob)
        const existing = documents[currentId]?.layers.find((layer) => layer.id === layerId)
        if (existing?.kind === 'raster' && existing.mask !== result.mask) {
          setDocuments((current) => {
            const pageDocument = current[currentId]
            if (!pageDocument) return current
            return {
              ...current,
              [currentId]: {
                ...pageDocument,
                layers: pageDocument.layers.map((layer) =>
                  layer.id === layerId && layer.kind === 'raster' ? { ...layer, mask: result.mask } : layer,
                ),
              },
            }
          })
        }
      } catch (maskError) {
        setError(maskError instanceof Error ? maskError.message : String(maskError))
      }
    },
    [currentId, documents],
  )

  useEffect(() => {
    if (!currentId || !dirtyIds[currentId]) return
    const timer = window.setTimeout(async () => {
      const snapshotRevision = revision.current[currentId] ?? 0
      const snapshot = documents[currentId]
      if (!snapshot) return
      setSavingIds((current) => ({ ...current, [currentId]: true }))
      try {
        const saved = await api.saveEmbedPage(snapshot)
        if ((revision.current[currentId] ?? 0) === snapshotRevision) {
          setDocuments((current) => ({ ...current, [currentId]: saved }))
          setDirtyIds((current) => ({ ...current, [currentId]: false }))
        }
      } catch (saveError) {
        setPageError(saveError instanceof Error ? saveError.message : String(saveError))
      } finally {
        setSavingIds((current) => ({ ...current, [currentId]: false }))
      }
    }, AUTOSAVE_DELAY)
    return () => window.clearTimeout(timer)
  }, [currentId, documents, dirtyIds])

  const runJob = useCallback(
    async (starter: () => Promise<Job>) => {
      let started: Job
      try {
        started = await starter()
      } catch (startError) {
        setError(startError instanceof Error ? startError.message : String(startError))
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
      if (finished.status === 'error') {
        setError(finished.errors[0] ?? 'job failed')
      }
      window.setTimeout(() => {
        setJob((current) => (current?.id === finished.id ? null : current))
      }, 2500)
      return finished
    },
    [],
  )

  const removeRegions = useCallback(async () => {
    if (!currentId || pendingRegions.length === 0) return
    const pageId = currentId
    const finished = await runJob(() => api.removeEmbedRegions(pageId, pendingRegions))
    if (finished?.status === 'done') {
      setPendingRegions([])
      try {
        const reloaded = await api.embedPage(pageId)
        setDocuments((current) => ({ ...current, [pageId]: reloaded }))
        const created = (finished.result?.layers as string[] | undefined) ?? []
        if (created.length) setSelectedId(created[created.length - 1])
        setTool('erase')
      } catch (reloadError) {
        setError(reloadError instanceof Error ? reloadError.message : String(reloadError))
      }
    }
  }, [currentId, pendingRegions, runJob])

  const syncText = useCallback(async () => {
    if (!currentId) return
    const pageId = currentId
    setSyncing(true)
    try {
      const result = await api.syncEmbedPage(pageId)
      const reloaded = await api.embedPage(pageId)
      setDocuments((current) => ({ ...current, [pageId]: reloaded }))
      if (result.created === 0) {
        setError('No new translated bubbles to import.')
      } else if (result.layers.length) {
        setSelectedId(result.layers[result.layers.length - 1])
        setTool('select')
      }
      setDirtyIds((current) => ({ ...current, [pageId]: false }))
    } catch (syncError) {
      setError(syncError instanceof Error ? syncError.message : String(syncError))
    } finally {
      setSyncing(false)
    }
  }, [currentId])

  const startExport = useCallback(
    async (overwrite: boolean) => {
      if (!info) return
      setConfirmExport(null)
      const ids = exportScope === 'page' && page ? [page.id] : info.pages.map((item) => item.id)
      const finished = await runJob(() => api.exportEmbed(ids, exportFormat, overwrite))
      if (finished?.status === 'done') {
        api
          .embedExportStatus(ids, exportFormat)
          .then(setExportStatus)
          .catch(() => undefined)
      }
    },
    [exportFormat, exportScope, info, page, runJob],
  )

  const exportNow = useCallback(async () => {
    if (!info) return
    const ids = exportScope === 'page' && page ? [page.id] : info.pages.map((item) => item.id)
    try {
      const state = await api.embedExportStatus(ids, exportFormat)
      if (state.existing > 0) {
        setConfirmExport(state)
        return
      }
      await startExport(false)
    } catch (exportError) {
      setError(exportError instanceof Error ? exportError.message : String(exportError))
    }
  }, [exportFormat, exportScope, info, page, startExport])

  const addText = useCallback(() => {
    if (!currentId || !page) return
    const layer: EmbedLayer = {
      kind: 'text',
      id: `text-${Math.random().toString(16).slice(2, 10)}`,
      name: '',
      visible: true,
      opacity: 1,
      x: Math.round(page.width * 0.4),
      y: Math.round(page.height * 0.2),
      w: 1,
      h: 1,
      text: '文字',
      fontSize: Math.round(page.height * 0.02),
      lineHeight: 1.05,
      columnGap: 0.15,
      color: '#000000',
      bubbleId: null,
    }
    updateDocument(currentId, (pageDocument) => ({ ...pageDocument, layers: [...pageDocument.layers, layer] }))
    setSelectedId(layer.id)
    setTool('select')
  }, [currentId, page, updateDocument])

  const deleteLayer = useCallback(() => {
    if (!currentId || !selectedId) return
    updateDocument(currentId, (pageDocument) => ({
      ...pageDocument,
      layers: pageDocument.layers.filter((layer) => layer.id !== selectedId),
    }))
    setSelectedId(null)
  }, [currentId, selectedId, updateDocument])

  const moveLayer = useCallback(
    (layerId: string, delta: number) => {
      if (!currentId) return
      updateDocument(currentId, (pageDocument) => {
        const index = pageDocument.layers.findIndex((layer) => layer.id === layerId)
        const target = index + delta
        if (index < 0 || target < 0 || target >= pageDocument.layers.length) return pageDocument
        const layers = [...pageDocument.layers]
        const [layer] = layers.splice(index, 1)
        layers.splice(target, 0, layer)
        return { ...pageDocument, layers }
      })
    },
    [currentId, updateDocument],
  )

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
      if ((event.key === 'Delete' || event.key === 'Backspace') && selectedId) {
        event.preventDefault()
        deleteLayer()
      }
      if (event.key === 'Escape') setPendingRegions([])
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [deleteLayer, selectedId])

  const pickFolder = async () => {
    setOpening(true)
    setError(null)
    try {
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
      <EmbedLanding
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
        <EmbedTopBar
          info={info}
          page={page}
          index={index}
          tool={tool}
          brushSize={brushSize}
          tint={tint}
          pendingCount={pendingRegions.length}
          job={job}
          dirty={dirty}
          saving={saving}
          onTool={(next) => {
            setTool(next)
            if (next !== 'region') setPendingRegions([])
            if (next === 'erase') {
              const current = layers.find((layer) => layer.id === selectedId)
              if (!current || current.kind !== 'raster') {
                const topmost = [...layers].reverse().find((layer) => layer.kind === 'raster')
                setSelectedId(topmost ? topmost.id : null)
              }
            }
          }}
          onBrushSize={setBrushSize}
          onToggleTint={() => setTint((value) => !value)}
          onClearRegions={() => setPendingRegions([])}
          onRemoveRegions={() => void removeRegions()}
          onCancelJob={() => {
            if (job) void api.cancelJob(job.id)
          }}
          onPrev={() => currentId && index > 0 && selectPage(info.pages[index - 1].id)}
          onNext={() =>
            currentId && index >= 0 && index < info.pages.length - 1 && selectPage(info.pages[index + 1].id)
          }
          onOpenFolder={() => void pickFolder()}
        />
      )}

      <div className="flex min-h-0 flex-1">
        {page && document ? (
          <div className="relative min-w-0 flex-1">
            <EmbedCanvas
              page={page}
              layers={layers}
              selectedId={selectedId}
              tool={tool}
              brushSize={brushSize}
              tint={tint}
              pendingRegions={pendingRegions}
              onSelect={setSelectedId}
              onLayerChange={changeLayer}
              onAddRegion={(box) => setPendingRegions((current) => [...current, box])}
              onMaskCommit={(id, mask) => void commitMask(id, mask)}
              onTextMetrics={handleTextMetrics}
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

        {page && (
          <EmbedSidebar
            page={page}
            layers={layers}
            selectedId={selectedId}
            status={status}
            job={job}
            dirty={dirty}
            saving={saving}
            syncing={syncing}
            exportFormat={exportFormat}
            exportScope={exportScope}
            exportStatus={exportStatus}
            onSelect={setSelectedId}
            onChangeLayer={changeLayer}
            onMoveLayer={moveLayer}
            onAddText={addText}
            onDelete={deleteLayer}
            onSync={() => void syncText()}
            onExport={() => void exportNow()}
            onExportFormat={setExportFormat}
            onExportScope={setExportScope}
            onUseEraser={() => setTool('erase')}
          />
        )}
      </div>

      {info.pages.length > 1 && currentId && (
        <EmbedFilmstrip
          pages={info.pages}
          currentId={currentId}
          onSelect={(id) => {
            selectPage(id)
            setSelectedId(null)
            setPendingRegions([])
          }}
        />
      )}

      {confirmExport && (
        <ConfirmOverwrite
          dir={confirmExport.dir}
          existing={confirmExport.existing}
          total={confirmExport.total}
          samples={confirmExport.samples}
          busy={job?.status === 'running'}
          onCancel={() => setConfirmExport(null)}
          onConfirm={() => void startExport(true)}
        />
      )}
    </div>
  )
}
