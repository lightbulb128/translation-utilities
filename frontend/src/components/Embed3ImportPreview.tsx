import { useEffect, useRef, useState } from 'react'
import { api, type Embed3ImportChoice, type Embed3ImportResult } from '../api'

type Props = {
  result: Embed3ImportResult
  busy: boolean
  onCancel: () => void
  onApply: (choices: Embed3ImportChoice[]) => void
}

export function Embed3ImportPreview({ result, busy, onCancel, onApply }: Props) {
  const [choices, setChoices] = useState<Embed3ImportChoice[]>(() => result.entries.map((entry) => ({
    id: entry.id, importText: true, useAnalysis: Boolean(entry.analyzed), applyCleanup: false,
  })))
  const [showCleaned, setShowCleaned] = useState(false)
  const [url, setUrl] = useState(result.previewUrl)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [imageBusy, setImageBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)

  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => {
      setPreviewBusy(true)
      setError(null)
      api.embed3PreviewImport(result.document.pageId, result.token, choices, showCleaned)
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
  }, [choices, result.document.pageId, result.token, showCleaned])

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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-6 backdrop-blur-sm">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby="smart-import-title"
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !busy) onCancel()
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
        className="flex h-[90vh] w-full max-w-6xl flex-col rounded-xl border border-ink-700 bg-ink-900 shadow-2xl outline-none"
      >
        <header className="border-b border-ink-700 px-5 py-3">
          <h2 id="smart-import-title" className="text-sm font-semibold text-ink-0">Smart import preview</h2>
          <p className="mt-1 text-[12px] text-ink-400">
            {result.created.length} new, {result.updated.length} re-laid out. Only your selected font is used;
            only inside-balloon entries receive analyzed typography. Outside text uses plain box-based layout.
            Nothing is applied until you confirm.
          </p>
          <label className="mt-2 flex items-center gap-2 text-[12px] text-ink-300">
            <input type="checkbox" checked={showCleaned} disabled={busy}
              onChange={(event) => { setPreviewBusy(true); setShowCleaned(event.target.checked) }} />
            Show cleaned result
          </label>
          <p className="mt-1 text-[11px] text-ink-500">
            {showCleaned ? 'Showing selected solid fills without tint.' : 'Blue tint marks the exact selected cleanup masks; tint is never exported.'}
            {(previewBusy || imageBusy) && ' Updating preview…'}
          </p>
        </header>
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 items-center justify-center overflow-auto bg-ink-950 p-3">
              <img ref={image}
                src={url}
                alt="Proposed text placement on the page"
                onLoad={() => setImageBusy(false)}
                onError={() => { setImageBusy(false); setError('Preview could not be loaded. Cancel and prepare a new import.') }}
                className={`max-h-full max-w-full object-contain ${previewBusy ? 'opacity-50' : ''}`}
              />
          </div>
          <div className="scroll-thin w-80 shrink-0 overflow-y-auto border-l border-ink-700 p-4">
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
            onClick={() => onApply(choices)}
            className="rounded bg-accent-500 px-3 py-1.5 text-[12px] font-semibold text-on-accent disabled:opacity-50">
            {busy ? 'Applying…' : 'Apply import'}
          </button>
        </footer>
      </div>
    </div>
  )
}
