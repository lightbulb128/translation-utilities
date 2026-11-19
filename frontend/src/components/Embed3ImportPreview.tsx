import { useCallback, useEffect, useRef, useState } from 'react'
import { Loader2, Maximize2, Minus, Plus } from 'lucide-react'
import {
  api, type Embed3ImportChoice, type Embed3ImportResult, type Embed3ImportPreviewResult,
  type InpaintModelOption, type Job,
} from '../api'
import { Embed3NumberInput } from './Embed3NumberInput'

type Props = {
  result: Embed3ImportResult
  busy: boolean
  onCancel: () => void
  onApply: (choices: Embed3ImportChoice[], removeRaster: boolean) => void
}

const MIN_ZOOM = 0.2
const MAX_ZOOM = 8
const ZOOM_STEP = 1.25

type View = { zoom: number; x: number; y: number }

const FIT_VIEW: View = { zoom: 1, x: 0, y: 0 }
const MODEL_NAMES = { lama: 'LaMa Manga', aot: 'AOT Inpainting', rorem: 'RORem (generative)', flux2: 'FLUX.2 (generative)', flux3: 'FLUX.3 Image Klein (generative)' } as const
const controlClass = 'w-full rounded border border-ink-700 bg-ink-950 px-2 py-1.5 text-[12px] text-ink-200 disabled:opacity-40'
const buttonClass = 'rounded border border-ink-700 px-2 py-1 text-[11px] text-ink-300 hover:bg-ink-800 disabled:opacity-40'

function isModel(mode: Embed3ImportChoice['cleanupMode']) {
  return mode !== undefined && mode !== 'none' && mode !== 'color'
}

export function Embed3ImportPreview({ result, busy, onCancel, onApply }: Props) {
  const [choices, setChoices] = useState<Embed3ImportChoice[]>(() => result.entries.map((entry) => ({
    id: entry.id, importText: true, useAnalysis: Boolean(entry.analyzed), applyCleanup: false,
    // Inside balloons default to the proposed colour cleanup; outside text starts at None.
    cleanupMode: entry.kind === 'inside_bubble' && entry.cleanup ? 'color' : 'none',
    maskGrow: 0, seed: 0, prompt: '', flatFill: true,
  })))
  const [selectedId, setSelectedId] = useState(result.entries[0]?.id ?? '')
  const [filter, setFilter] = useState('all')
  const [previewMode, setPreviewMode] = useState<'original' | 'cleaned70' | 'cleaned100'>('cleaned70')
  const [removeRaster, setRemoveRaster] = useState(false)
  const existingFills = result.document.fills.length
  const [url, setUrl] = useState(result.previewUrl)
  const [preview, setPreview] = useState<Embed3ImportPreviewResult | null>(null)
  const [previewBusy, setPreviewBusy] = useState(true)
  const [imageBusy, setImageBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [models, setModels] = useState<InpaintModelOption[]>([])
  const [modelError, setModelError] = useState<string | null>(null)
  const [modelTick, setModelTick] = useState(0)
  const [job, setJob] = useState<Job | null>(null)
  const [starting, setStarting] = useState(false)
  const [jobError, setJobError] = useState<string | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [generation, setGeneration] = useState<{ keys: Record<string, string>; removeRaster: boolean } | null>(null)
  const jobRef = useRef<string | null>(null)
  const [closing, setClosing] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; startX: number; startY: number } | null>(null)
  const [view, setView] = useState<View>(FIT_VIEW)
  const [dragging, setDragging] = useState(false)
  const jobActive = starting || job?.status === 'queued' || job?.status === 'running'
  const entry = result.entries.find((entry) => entry.id === selectedId) ?? result.entries[0]
  const choice = choices.find((choice) => choice.id === entry?.id)
  const state = preview?.states.find((state) => state.id === entry?.id)
  const layer = preview?.layers.find((layer) => layer.id === entry?.basic.id) ?? entry?.basic
  const sources = entry?.basic.selections ?? []
  const maskId = choice?.maskId ?? sources.find((source) => source.kind === 'cleanup')?.id
    ?? sources.find((source) => source.kind === 'text')?.id ?? sources[0]?.id
  const pending = preview?.states.filter((state) => state.status === 'pending').length ?? 0

  useEffect(() => {
    let active = true
    api.inpaintStatus()
      .then((status) => { if (active) { setModels(status.models); setModelError(null) } })
      .catch((cause: unknown) => { if (active) setModelError(cause instanceof Error ? cause.message : String(cause)) })
    return () => { active = false }
  }, [modelTick])

  useEffect(() => {
    if (!job?.id || !jobRef.current) return
    let active = true
    let timer: number | undefined
    const poll = async () => {
      try {
        const next = await api.job(job.id)
        if (!active) return
        setJob(next)
        if (next.status === 'queued' || next.status === 'running') {
          timer = window.setTimeout(() => void poll(), 600)
        } else {
          jobRef.current = null
          setJobError(next.status === 'error' ? next.errors.join('\n') : null)
          setPreviewBusy(true)
          setRefresh((value) => value + 1)
        }
      } catch (cause) {
        if (active) setJobError(`Could not read cleanup job: ${cause instanceof Error ? cause.message : String(cause)}`)
      }
    }
    void poll()
    return () => { active = false; window.clearTimeout(timer) }
  }, [job?.id, refresh])

  useEffect(() => () => {
    if (jobRef.current) void api.cancelJob(jobRef.current).catch((cause: unknown) => {
      console.error('Could not cancel import cleanup job on close', cause)
    })
  }, [])

  const zoomAt = useCallback((factor: number, clientX?: number, clientY?: number) => {
    const element = viewport.current
    if (!element) return
    const rect = element.getBoundingClientRect()
    // Keep the point under the cursor (or the viewport centre) fixed while scaling.
    const pointX = (clientX ?? rect.left + rect.width / 2) - rect.left - rect.width / 2
    const pointY = (clientY ?? rect.top + rect.height / 2) - rect.top - rect.height / 2
    setView((current) => {
      const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current.zoom * factor))
      const ratio = zoom / current.zoom
      return {
        zoom,
        x: pointX - (pointX - current.x) * ratio,
        y: pointY - (pointY - current.y) * ratio,
      }
    })
  }, [])

  useEffect(() => {
    const element = viewport.current
    if (!element) return
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      // Trackpads send small deltas, a mouse wheel a ~100 px notch; scale smoothly.
      const factor = Math.min(2, Math.max(0.5, Math.pow(1.0015, -event.deltaY)))
      zoomAt(factor, event.clientX, event.clientY)
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [zoomAt])

  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => {
      setPreviewBusy(true)
      setError(null)
      api.embed3PreviewImport(
        result.document.pageId, result.token, choices, previewMode !== 'original',
        removeRaster, selectedId, previewMode === 'original',
        previewMode === 'cleaned100' ? 1 : 0.7,
      )
        .then((preview) => {
          if (!active) return
          setPreview(preview)
          setUrl(preview.url)
          setImageBusy(preview.url !== image.current?.getAttribute('src') || !image.current?.complete)
          if (preview.url === image.current?.getAttribute('src') && image.current.complete && !image.current.naturalWidth) {
            setError('Preview could not be loaded. Cancel and prepare a new import.')
          }
        })
        .catch((cause: unknown) => {
          if (active) setError(cause instanceof Error ? cause.message : String(cause))
        })
        .finally(() => { if (active) setPreviewBusy(false) })
    }, 180)
    return () => { active = false; window.clearTimeout(timer) }
  }, [choices, removeRaster, result.document.pageId, result.token, previewMode, selectedId, refresh])

  const change = (id: string, patch: Partial<Embed3ImportChoice>) => {
    setPreviewBusy(true)
    setChoices((current) => current.map((choice) => choice.id === id ? { ...choice, ...patch } : choice))
  }
  const bulk = (field: 'importText' | 'useAnalysis' | 'applyCleanup', value: boolean) => {
    setPreviewBusy(true)
    setChoices((current) => current.map((choice): Embed3ImportChoice => {
      const entry = result.entries.find((item) => item.id === choice.id)
      if (field === 'applyCleanup') {
        return { ...choice, cleanupMode: value && entry?.cleanup ? 'color' : 'none', applyCleanup: false }
      }
      return { ...choice, [field]: value }
    }))
  }

  const generate = async (onlySelected = false, regenerate = false) => {
    let requested = choices
    if (regenerate && choice) {
      const seed = crypto.getRandomValues(new Uint32Array(1))[0] & 0x7fffffff
      requested = choices.map((item) => item.id === choice.id ? { ...item, seed } : item)
      setChoices(requested)
      setPreviewBusy(true)
    }
    const work = requested.map((item): Embed3ImportChoice => onlySelected && item.id !== selectedId
      ? { ...item, cleanupMode: 'none' } : item)
    setStarting(true)
    setJobError(null)
    setGeneration({
      keys: Object.fromEntries(work.filter((item) => isModel(item.cleanupMode))
        .map((item) => [item.id, JSON.stringify(item)])),
      removeRaster,
    })
    try {
      const next = await api.embed3GenerateCleanup(result.document.pageId, result.token, work, removeRaster)
      jobRef.current = next.id
      setJob(next)
    } catch (cause) {
      setJobError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setStarting(false)
    }
  }

  const cancel = async () => {
    setClosing(true)
    try {
      if (jobRef.current) {
        await api.cancelJob(jobRef.current)
        jobRef.current = null
      }
      onCancel()
    } catch (cause) {
      setJobError(cause instanceof Error ? cause.message : String(cause))
      setClosing(false)
    }
  }

  const statusLabel = (id: string) => {
    const current = choices.find((choice) => choice.id === id)
    const state = preview?.states.find((state) => state.id === id)
    const sameJob = generation?.removeRaster === removeRaster && generation.keys[id] === JSON.stringify(current)
    if (sameJob && jobActive) {
      const region = result.entries.find((entry) => entry.id === id)
      return job?.current?.startsWith(`Region ${(region?.order ?? 0) + 1} ·`) ? 'Running' : 'Queued'
    }
    if (state?.status === 'ready') return 'Ready'
    if (state?.status === 'none') return 'No cleanup'
    if (sameJob && jobError) return 'Failed / retry'
    return 'Not generated'
  }

  useEffect(() => {
    const previous = document.activeElement
    panel.current?.focus()
    return () => {
      if (previous instanceof HTMLElement) previous.focus()
    }
  }, [])

  return (
    <div className="fixed inset-0 z-50 flex bg-black/80 backdrop-blur-sm">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby="smart-import-title"
        tabIndex={-1}
        onKeyDown={(event) => {
          const editable = event.target instanceof HTMLElement && (
            event.target.matches('input, textarea, select') || event.target.isContentEditable
          )
          if (event.key === 'Escape' && !editable && !busy && !closing) void cancel()
          if (!editable && !event.ctrlKey && !event.metaKey && !event.altKey) {
            if (event.key === '0') {
              event.preventDefault()
              setView(FIT_VIEW)
            } else if (event.key === '+' || event.key === '=') {
              event.preventDefault()
              zoomAt(ZOOM_STEP)
            } else if (event.key === '-' || event.key === '_') {
              event.preventDefault()
              zoomAt(1 / ZOOM_STEP)
            }
          }
          if (event.key === 'Tab') {
            const controls = panel.current?.querySelectorAll<HTMLElement>(
              'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)',
            )
            if (!controls?.length) {
              event.preventDefault()
              return
            }
            const first = controls[0]
            const last = controls[controls.length - 1]
            if (event.shiftKey && (document.activeElement === first || document.activeElement === panel.current)) {
              event.preventDefault()
              last.focus()
            } else if (!event.shiftKey && document.activeElement === last) {
              event.preventDefault()
              first.focus()
            }
          }
        }}
        className="flex h-full w-full flex-col border-ink-700 bg-ink-900 outline-none"
      >
        <header className="shrink-0 border-b border-ink-700 px-5 py-3">
          <div className="flex flex-wrap items-start gap-x-6 gap-y-2">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 id="smart-import-title" className="text-sm font-semibold text-ink-0">Smart import review</h2>
                {(previewBusy || imageBusy) && (
                  <span role="status" aria-label="Updating preview" title="Updating preview">
                    <Loader2 size={13} className="animate-spin text-ink-400" />
                  </span>
                )}
                {previewMode !== 'original' && pending > 0 && (
                  <span className="text-[11px] text-ink-500">{pending} pending cleanup(s) not shown</span>
                )}
              </div>
              <p className="mt-1 text-[12px] text-ink-400">
                {result.created.length} new, {result.updated.length} re-laid out. Only your selected font and line
                height are inherited. Inside text starts analyzed; outside text starts basic. Cleanup is opt-in.
                Model generation only runs when requested. Nothing is applied until you confirm.
              </p>
            </div>
            <div className="w-[23rem] shrink-0">
              <label className="flex items-center gap-2 text-[12px] text-ink-300">
                Preview
                <select aria-label="Preview mode" value={previewMode} disabled={busy} className={controlClass}
                  onChange={(event) => { setPreviewBusy(true); setPreviewMode(event.target.value as typeof previewMode) }}>
                  <option value="original">Original scan</option>
                  <option value="cleaned70">Cleaned result 70% opaque + proposed text</option>
                  <option value="cleaned100">Cleaned result 100% opaque + proposed text</option>
                </select>
              </label>
              <p className="mt-1 text-[11px] text-ink-500">
                Preview only; nothing here is saved or exported. The proposed text is drawn over
                the selected cleanup.
              </p>
              <label className="mt-2 flex items-center gap-2 text-[12px] text-ink-300">
                <input type="checkbox" checked={removeRaster} disabled={busy || !existingFills}
                  onChange={(event) => { setPreviewBusy(true); setRemoveRaster(event.target.checked) }} />
                Remove old rasterized edits
              </label>
              <p className="mt-1 text-[11px] text-ink-500">
                {existingFills === 0
                  ? 'This page has no raster edits yet.'
                  : removeRaster
                    ? `The ${existingFills} existing raster edit(s) will be removed. Generated results use this new baseline.`
                    : `The ${existingFills} existing raster edit(s) are kept. Cleanup is generated against their full-opacity layer.`}
              </p>
            </div>
          </div>
        </header>
        <div className="flex min-h-0 flex-1">
          <aside className="scroll-thin w-48 shrink-0 overflow-y-auto border-r border-ink-700 p-3 lg:w-56" aria-label="Import regions">
            <label className="text-[11px] text-ink-400">
              Regions
              <select aria-label="Filter regions" className={`${controlClass} mt-1`} value={filter}
                onChange={(event) => setFilter(event.target.value)}>
                <option value="all">All regions</option>
                <option value="pending">Pending cleanup</option>
                <option value="warnings">Warnings</option>
              </select>
            </label>
            {(['importText', 'useAnalysis', 'applyCleanup'] as const).map((field) => (
              <div key={field} className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-ink-300">
                <span className="w-full">{field === 'importText' ? 'Import text' : field === 'useAnalysis' ? 'Analyzed typography' : 'Suggested color cleanup'}</span>
                <button className={buttonClass} disabled={busy} onClick={() => bulk(field, true)}>All</button>
                <button className={buttonClass} disabled={busy} onClick={() => bulk(field, false)}>None</button>
              </div>
            ))}
            <p className="mt-2 text-[10px] text-ink-500">Bulk actions affect all entries, including hidden ones.</p>
            {result.entries.filter((entry) => filter === 'all'
              || filter === 'pending' && preview?.states.some((state) => state.id === entry.id && state.status === 'pending')
              || filter === 'warnings' && (entry.warnings.length > 0
                || preview?.states.some((state) => state.id === entry.id && state.warnings.length > 0)))
              .map((entry) => (
                <button key={entry.id} type="button" aria-pressed={selectedId === entry.id} disabled={busy}
                  onClick={() => { setSelectedId(entry.id); setPreviewBusy(true) }}
                  className={`mt-3 w-full rounded border p-2 text-left ${selectedId === entry.id
                    ? 'border-accent-500 bg-ink-800' : 'border-ink-700'} disabled:opacity-40`}>
                  <span className="text-[11px] text-ink-200">Region {entry.order + 1} · {entry.kind === 'inside_bubble' ? 'Inside' : 'Outside'}</span>
                  <span className="mt-1 block truncate text-[12px] text-ink-400">{entry.basic.text}</span>
                  <span className="mt-1 block text-[10px] text-ink-500">{previewBusy ? 'Updating…' : statusLabel(entry.id)}</span>
                </button>
              ))}
          </aside>
          <div
            ref={viewport}
            className={`relative min-w-0 flex-1 touch-none select-none overflow-hidden bg-ink-950 ${
              dragging ? 'cursor-grabbing' : 'cursor-grab'
            }`}
            onPointerDown={(event) => {
              if (event.button !== 0 && event.button !== 1) return
              event.currentTarget.setPointerCapture(event.pointerId)
              drag.current = { x: event.clientX, y: event.clientY, startX: view.x, startY: view.y }
              setDragging(true)
            }}
            onPointerMove={(event) => {
              const start = drag.current
              if (!start) return
              setView((current) => ({
                ...current,
                x: start.startX + event.clientX - start.x,
                y: start.startY + event.clientY - start.y,
              }))
            }}
            onPointerUp={(event) => {
              if (!drag.current) return
              drag.current = null
              setDragging(false)
              event.currentTarget.releasePointerCapture(event.pointerId)
            }}
            onPointerCancel={() => {
              drag.current = null
              setDragging(false)
            }}
            onDoubleClick={(event) => {
              if (view.zoom === FIT_VIEW.zoom && view.x === 0 && view.y === 0) {
                zoomAt(2, event.clientX, event.clientY)
              } else {
                setView(FIT_VIEW)
              }
            }}
          >
            <img ref={image}
              src={url}
              alt="Proposed text placement on the page"
              draggable={false}
              onLoad={() => setImageBusy(false)}
              onError={() => { setImageBusy(false); setError('Preview could not be loaded. Cancel and prepare a new import.') }}
              style={{
                transform: `translate(-50%, -50%) translate(${view.x}px, ${view.y}px) scale(${view.zoom})`,
              }}
              className={`pointer-events-none absolute left-1/2 top-1/2 max-h-[calc(100%-1rem)] max-w-[calc(100%-1rem)] object-contain ${
                previewBusy ? 'opacity-50' : ''
              }`}
            />
            <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-end justify-between gap-3 p-2">
              <div className="pointer-events-auto flex items-center gap-0.5 rounded-md border border-ink-700 bg-ink-900/90 px-1 py-0.5 text-ink-300 shadow-lg"
                onPointerDown={(event) => event.stopPropagation()}
                onDoubleClick={(event) => event.stopPropagation()}
              >
                <button type="button" aria-label="Zoom out" title="Zoom out (−)"
                  onClick={() => zoomAt(1 / ZOOM_STEP)}
                  className="grid h-6 w-6 place-items-center rounded hover:bg-ink-800 hover:text-ink-0">
                  <Minus size={12} />
                </button>
                <span className="w-11 text-center font-mono text-[11px]">{Math.round(view.zoom * 100)}%</span>
                <button type="button" aria-label="Zoom in" title="Zoom in (+)"
                  onClick={() => zoomAt(ZOOM_STEP)}
                  className="grid h-6 w-6 place-items-center rounded hover:bg-ink-800 hover:text-ink-0">
                  <Plus size={12} />
                </button>
                <button type="button" aria-label="Fit preview" title="Fit (0)"
                  onClick={() => setView(FIT_VIEW)}
                  className="ml-1 flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] hover:bg-ink-800 hover:text-ink-0">
                  <Maximize2 size={11} /> Fit
                </button>
              </div>
              <span className="rounded bg-ink-900/80 px-1.5 py-0.5 text-[10px] text-ink-500">
                Drag to pan · wheel to zoom · double-click to fit
              </span>
            </div>
          </div>
          <aside className="scroll-thin w-72 shrink-0 overflow-y-auto border-l border-ink-700 p-4 xl:w-80" aria-label="Region settings">
            {entry && choice && layer && (
              <div key={entry.id}>
                <h3 className="mb-2 text-[11px] font-semibold text-ink-300">
                  Region {entry.order + 1} · {entry.kind === 'inside_bubble' ? 'Inside balloon' : 'Outside balloon'}
                </h3>
                <div className="mb-2 space-y-1 text-[11px] text-ink-300">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" aria-label={`Import region ${entry.order + 1}`}
                      checked={choice.importText} disabled={busy}
                      onChange={(event) => change(entry.id, { importText: event.target.checked })} />
                    Import text
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" aria-label={`Analyze region ${entry.order + 1}`}
                      checked={choice.useAnalysis} disabled={busy}
                      onChange={(event) => change(entry.id, { useAnalysis: event.target.checked })} />
                    Use analyzed typography
                  </label>
                </div>
                {entry.kind === 'outside_bubble' && choice.useAnalysis && (
                  <p className="mb-2 text-[11px] text-amber-300 light:text-amber-700">Artwork and screentones can make outside-text analysis unreliable. Check the proposal.</p>
                )}
                <p className="whitespace-pre-wrap text-[12px] text-ink-200">{layer.text}</p>
                <p className="mt-1 font-mono text-[10px] text-ink-500">
                  {layer.fontSize.toFixed(1)} px · {layer.vertical ? 'vertical' : 'horizontal'} · {layer.color}
                  {layer.rotation ? ` · ${layer.rotation}°` : ''}
                </p>
                <p className="mt-2 text-[11px] text-ink-500">Basic keeps typed line breaks, with black unrotated box-fitted text. Typography and cleanup are independent.</p>
                <label className="mt-4 block text-[11px] text-ink-300">
                  Clearing method
                  <select aria-label="Clearing method" className={`${controlClass} mt-1`} disabled={busy}
                    value={choice.cleanupMode ?? 'none'}
                    onChange={(event) => change(entry.id, { cleanupMode: event.target.value as Embed3ImportChoice['cleanupMode'], applyCleanup: false })}>
                    <option value="none">None</option>
                    <option value="color">Detected-color fill</option>
                    {Object.entries(MODEL_NAMES).map(([id, name]) => {
                      const model = models.find((model) => model.id === id)
                      return <option key={id} value={id} disabled={!model?.available}>
                        {name}{!model ? ' — checking availability' : !model.available ? ` — ${model.detail ?? 'unavailable'}` : ''}
                      </option>
                    })}
                  </select>
                </label>
                <label className="mt-3 block text-[11px] text-ink-300">
                  Cleanup mask
                  <select aria-label="Cleanup mask" className={`${controlClass} mt-1`} value={maskId ?? ''} disabled={busy}
                    onChange={(event) => change(entry.id, { maskId: event.target.value })}>
                    {sources.map((source) => <option key={source.id} value={source.id}>{source.name}</option>)}
                  </select>
                </label>
                <label className="mt-3 block text-[11px] text-ink-300">
                  Mask growth (document px)
                  <Embed3NumberInput value={choice.maskGrow ?? 0} min={0} max={64} integer disabled={busy}
                    ariaLabel="Mask growth" className={`${controlClass} mt-1`}
                    onChange={(maskGrow) => change(entry.id, { maskGrow })} />
                </label>
                <p className="mt-2 text-[11px] text-ink-500">Growth covers missed glyph edges. Neighboring text boxes are protected. Changing options never starts a model.</p>
                {isModel(choice.cleanupMode) && (
                  <div className="mt-4 space-y-3">
                    <label className="block text-[11px] text-ink-300">
                      Seed
                      <Embed3NumberInput value={choice.seed ?? 0} min={0} max={2147483647} integer disabled={busy}
                        ariaLabel="Cleanup seed" className={`${controlClass} mt-1`}
                        onChange={(seed) => change(entry.id, { seed })} />
                    </label>
                    {(choice.cleanupMode === 'rorem' || choice.cleanupMode === 'flux2' || choice.cleanupMode === 'flux3') && (
                      <label className="block text-[11px] text-ink-300">
                        {choice.cleanupMode === 'flux3' ? 'Finished scene (empty uses default)' : 'Prompt (empty uses model default)'}
                        <textarea aria-label="Cleanup prompt" className={`${controlClass} mt-1`} rows={3}
                          maxLength={4000} value={choice.prompt ?? ''} disabled={busy}
                          onChange={(event) => change(entry.id, { prompt: event.target.value })} />
                      </label>
                    )}
                    {choice.cleanupMode === 'flux3' && (
                      <label className="flex items-center gap-2 text-[11px] text-ink-300">
                        <input type="checkbox" checked={choice.upsamplePrompt ?? false} disabled={busy}
                          onChange={(event) => change(entry.id, { upsamplePrompt: event.target.checked })} />
                        Expand scene prompt locally (slower; extra model download)
                      </label>
                    )}
                    <label className="flex items-center gap-2 text-[11px] text-ink-300">
                      <input type="checkbox" checked={choice.flatFill ?? true} disabled={busy}
                        onChange={(event) => change(entry.id, { flatFill: event.target.checked })} />
                      Fast solid fill for uniform areas
                    </label>
                    <div className="flex flex-wrap gap-2">
                      <button className={buttonClass} disabled={busy || jobActive || previewBusy}
                        onClick={() => void generate(true)}>Generate cleanup</button>
                      {(choice.cleanupMode === 'rorem' || choice.cleanupMode === 'flux2' || choice.cleanupMode === 'flux3') && (
                        <button className={buttonClass} disabled={busy || jobActive || previewBusy}
                          onClick={() => void generate(true, true)}>Regenerate (new seed)</button>
                      )}
                    </div>
                    <p className="text-[11px] text-ink-500">{previewBusy ? 'Updating…' : statusLabel(entry.id)}. Previous settings are cached; returning to them does not rerun inference.</p>
                  </div>
                )}
                {state?.warnings.map((warning) => (
                  <p key={warning} className="mt-2 text-[11px] text-amber-300 light:text-amber-700">{warning}</p>
                ))}
                {entry.warnings.map((warning, index) => (
                  <p key={index} className="mt-2 text-[11px] text-amber-300 light:text-amber-700">{warning}</p>
                ))}
              </div>
            )}
          </aside>
        </div>
        {modelError && <p role="alert" className="px-5 py-2 text-[12px] text-red-400 light:text-red-700">
          Model status: {modelError} <button className={buttonClass} onClick={() => setModelTick((tick) => tick + 1)}>Retry status</button>
        </p>}
        {(job || jobError) && (
          <div aria-live="polite" className="flex shrink-0 items-center gap-3 border-t border-ink-700 px-5 py-2 text-[12px] text-ink-300">
            <span>{starting ? 'Queuing cleanup…' : `${job?.status ?? 'Failed'} · ${job?.done ?? 0}/${job?.total ?? 0} ${job?.current ?? ''}`}</span>
            {jobActive && <button className={buttonClass} onClick={() => {
              if (jobRef.current) void api.cancelJob(jobRef.current).then(setJob)
                .catch((cause: unknown) => setJobError(cause instanceof Error ? cause.message : String(cause)))
            }}>Cancel generation (after current region)</button>}
            {jobError && <span role="alert" className="max-h-20 overflow-y-auto whitespace-pre-wrap text-red-400 light:text-red-700">{jobError}</span>}
            {jobError && jobActive && <button className={buttonClass} onClick={() => setRefresh((value) => value + 1)}>Retry job status</button>}
          </div>
        )}
        {error && <p role="alert" className="px-5 py-2 text-[12px] text-red-400 light:text-red-700">{error}</p>}
        <footer className="flex items-center justify-end gap-2 border-t border-ink-700 px-5 py-3">
          <span className="mr-auto text-[11px] text-ink-500">{pending} cleanup(s) need generation. Apply never runs a model.</span>
          <button type="button" className={buttonClass} disabled={busy || jobActive || previewBusy || !pending}
            onClick={() => void generate()}>Generate all pending</button>
          <button type="button" disabled={busy || closing || starting} onClick={() => void cancel()}
            className="rounded border border-ink-700 px-3 py-1.5 text-[12px] text-ink-300 disabled:opacity-50">
            Cancel
          </button>
          <button type="button" disabled={busy || closing || jobActive || previewBusy || imageBusy || Boolean(error) || pending > 0
              || !choices.some((choice) => choice.importText || choice.cleanupMode !== 'none')}
            onClick={() => onApply(choices, removeRaster)}
            className="rounded bg-accent-500 px-3 py-1.5 text-[12px] font-semibold text-on-accent disabled:opacity-50">
            {busy ? 'Applying…' : 'Apply import'}
          </button>
        </footer>
      </div>
    </div>
  )
}
