import { useCallback, useEffect, useRef, useState } from 'react'
import { Maximize2, Minus, Plus } from 'lucide-react'
import { api, type Embed3ImportChoice, type Embed3ImportResult } from '../api'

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

export function Embed3ImportPreview({ result, busy, onCancel, onApply }: Props) {
  const [choices, setChoices] = useState<Embed3ImportChoice[]>(() => result.entries.map((entry) => ({
    id: entry.id, importText: true, useAnalysis: Boolean(entry.analyzed), applyCleanup: false,
  })))
  const [showCleaned, setShowCleaned] = useState(false)
  const [removeRaster, setRemoveRaster] = useState(false)
  const existingFills = result.document.fills.length
  const [url, setUrl] = useState(result.previewUrl)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [imageBusy, setImageBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; startX: number; startY: number } | null>(null)
  const [view, setView] = useState<View>(FIT_VIEW)
  const [dragging, setDragging] = useState(false)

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
      api.embed3PreviewImport(result.document.pageId, result.token, choices, showCleaned, removeRaster)
        .then((preview) => {
          if (!active) return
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
  }, [choices, removeRaster, result.document.pageId, result.token, showCleaned])

  const change = (id: string, patch: Partial<Embed3ImportChoice>) => {
    setPreviewBusy(true)
    setChoices((current) => current.map((choice) => choice.id === id ? { ...choice, ...patch } : choice))
  }
  const bulk = (field: 'importText' | 'useAnalysis' | 'applyCleanup', value: boolean) => {
    setPreviewBusy(true)
    setChoices((current) => current.map((choice) => {
      const entry = result.entries.find((item) => item.id === choice.id)
      if (field === 'useAnalysis' && !entry?.analyzed || field === 'applyCleanup' && !entry?.cleanup) return choice
      return { ...choice, [field]: value }
    }))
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
          if (event.key === 'Escape' && !busy) onCancel()
          if (!(event.target instanceof HTMLInputElement) && !event.ctrlKey && !event.metaKey && !event.altKey) {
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
            const controls = panel.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled)')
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
              <h2 id="smart-import-title" className="text-sm font-semibold text-ink-0">Smart import preview</h2>
              <p className="mt-1 text-[12px] text-ink-400">
                {result.created.length} new, {result.updated.length} re-laid out. Only your selected font and line
                height are used; only inside-balloon entries receive analyzed typography. Outside text uses plain
                box-based layout. Nothing is applied until you confirm.
              </p>
            </div>
            <div className="w-[23rem] shrink-0">
              <label className="flex items-center gap-2 text-[12px] text-ink-300">
                <input type="checkbox" checked={showCleaned} disabled={busy}
                  onChange={(event) => { setPreviewBusy(true); setShowCleaned(event.target.checked) }} />
                Show cleaned result
              </label>
              <p className="mt-1 text-[11px] text-ink-500">
                {showCleaned ? 'Showing selected solid fills without tint.' : 'Blue tint marks the exact selected cleanup masks; tint is never exported.'}
                {(previewBusy || imageBusy) && ' Updating preview…'}
              </p>
              <label className="mt-2 flex items-center gap-2 text-[12px] text-ink-300">
                <input type="checkbox" checked={removeRaster} disabled={busy || !existingFills}
                  onChange={(event) => { setPreviewBusy(true); setRemoveRaster(event.target.checked) }} />
                Remove old rasterized edits
              </label>
              <p className="mt-1 text-[11px] text-ink-500">
                {existingFills === 0
                  ? 'This page has no raster fills yet.'
                  : removeRaster
                    ? `The ${existingFills} existing fill(s) on this page will be deleted before the new cleanup fills are written.`
                    : `The ${existingFills} existing fill(s) on this page are kept; new cleanup fills paint over them.`}
              </p>
            </div>
          </div>
        </header>
        <div className="flex min-h-0 flex-1">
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
          <div className="scroll-thin w-80 shrink-0 overflow-y-auto border-l border-ink-700 p-4 xl:w-96">
            {(['importText', 'useAnalysis', 'applyCleanup'] as const).map((field) => (
              <div key={field} className="mb-2 flex items-center gap-2 text-[11px] text-ink-300">
                <span className="flex-1">{field === 'importText' ? 'Import text' : field === 'useAnalysis' ? 'Analyzed typography' : 'Apply cleanup'}</span>
                <button type="button" disabled={busy} aria-label={`Select all ${field}`}
                  onClick={() => bulk(field, true)}
                  className="text-accent-400 disabled:opacity-40">All</button>
                <button type="button" disabled={busy} aria-label={`Deselect all ${field}`}
                  onClick={() => bulk(field, false)}
                  className="text-accent-400 disabled:opacity-40">None</button>
              </div>
            ))}
            <p className="mt-2 text-[11px] text-ink-500">
              Text, typography and cleanup are independent choices. Without analysis, text keeps its original
              line breaks and uses black, unrotated box-based layout.
            </p>
            {result.entries.map((entry, index) => {
              const choice = choices[index]
              const layer = choice.useAnalysis && entry.analyzed ? entry.analyzed : entry.basic
              return (
              <div key={entry.id} className="mt-4 border-t border-ink-800 pt-3">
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
                      checked={choice.useAnalysis} disabled={busy || !entry.analyzed}
                      onChange={(event) => change(entry.id, { useAnalysis: event.target.checked })} />
                    Use analyzed typography
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" aria-label={`Clean region ${entry.order + 1}`}
                      checked={choice.applyCleanup} disabled={busy || !entry.cleanup}
                      onChange={(event) => change(entry.id, { applyCleanup: event.target.checked })} />
                    Apply cleanup {entry.cleanup ? `(${entry.cleanup.color})` : '(unavailable)'}
                  </label>
                </div>
                <p className="whitespace-pre-wrap text-[12px] text-ink-200">{layer.text}</p>
                <p className="mt-1 font-mono text-[10px] text-ink-500">
                  {layer.fontSize.toFixed(1)} px · {layer.vertical ? 'vertical' : 'horizontal'} · {layer.color}
                  {layer.rotation ? ` · ${layer.rotation}°` : ''}
                </p>
                {entry.warnings.map((warning, index) => (
                  <p key={index} className="mt-2 text-[11px] text-amber-300 light:text-amber-700">{warning}</p>
                ))}
              </div>
            )})}
          </div>
        </div>
        {error && <p role="alert" className="px-5 py-2 text-[12px] text-red-400 light:text-red-700">{error}</p>}
        <footer className="flex justify-end gap-2 border-t border-ink-700 px-5 py-3">
          <button type="button" disabled={busy} onClick={onCancel}
            className="rounded border border-ink-700 px-3 py-1.5 text-[12px] text-ink-300 disabled:opacity-50">
            Cancel
          </button>
          <button type="button" disabled={busy || previewBusy || imageBusy || Boolean(error)
              || !choices.some((choice) => choice.importText || choice.applyCleanup)}
            onClick={() => onApply(choices, removeRaster)}
            className="rounded bg-accent-500 px-3 py-1.5 text-[12px] font-semibold text-on-accent disabled:opacity-50">
            {busy ? 'Applying…' : 'Apply import'}
          </button>
        </footer>
      </div>
    </div>
  )
}
