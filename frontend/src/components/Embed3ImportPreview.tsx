import { useEffect, useRef, useState } from 'react'
import type { Embed3ImportResult } from '../api'

type Props = {
  result: Embed3ImportResult
  busy: boolean
  onCancel: () => void
  onApply: (includeCleanup: boolean) => void
}

export function Embed3ImportPreview({ result, busy, onCancel, onApply }: Props) {
  const [cleanup, setCleanup] = useState(false)
  const [imageError, setImageError] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const touched = new Set([...result.created, ...result.updated])
  const layers = result.document.texts.filter((layer) => touched.has(layer.id))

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
            size, direction, wrapping, position and colour are automatic. Nothing is applied until you confirm.
          </p>
        </header>
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1 items-center justify-center overflow-auto bg-ink-950 p-3">
            {imageError ? (
              <p role="alert" className="text-sm text-red-400 light:text-red-700">
                Preview could not be loaded. Cancel and prepare a new import.
              </p>
            ) : (
              <img
                src={cleanup ? result.cleanupPreviewUrl : result.previewUrl}
                alt="Proposed text placement on the page"
                onError={() => setImageError(true)}
                className="max-h-full max-w-full object-contain"
              />
            )}
          </div>
          <div className="scroll-thin w-80 shrink-0 overflow-y-auto border-l border-ink-700 p-4">
            <label className="flex items-start gap-2 text-[12px] text-ink-200">
              <input
                type="checkbox"
                checked={cleanup}
                disabled={busy || result.cleanup.length === 0}
                onChange={(event) => setCleanup(event.target.checked)}
              />
              Include {result.cleanup.length} suggested solid fill(s)
            </label>
            <p className="mt-2 text-[11px] text-ink-500">
              Cleanup is optional and uses the existing raster layer. Textured backgrounds and unsafe regions are skipped.
              Re-detect older pages to obtain associated masks.
            </p>
            {layers.map((layer) => (
              <div key={layer.id} className="mt-4 border-t border-ink-800 pt-3">
                <p className="whitespace-pre-wrap text-[12px] text-ink-200">{layer.text}</p>
                <p className="mt-1 font-mono text-[10px] text-ink-500">
                  {layer.fontSize.toFixed(1)} px · {layer.vertical ? 'vertical' : 'horizontal'} · {layer.color}
                  {layer.rotation ? ` · ${layer.rotation}°` : ''}
                </p>
              </div>
            ))}
            {result.warnings.length > 0 && (
              <section className="mt-4 text-[11px] text-amber-300 light:text-amber-700">
                <h3 className="font-semibold">Check these suggestions</h3>
                <ul className="mt-2 list-disc space-y-2 pl-4">
                  {result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
                </ul>
              </section>
            )}
          </div>
        </div>
        <footer className="flex justify-end gap-2 border-t border-ink-700 px-5 py-3">
          <button type="button" disabled={busy} onClick={onCancel}
            className="rounded border border-ink-700 px-3 py-1.5 text-[12px] text-ink-300 disabled:opacity-50">
            Cancel
          </button>
          <button type="button" disabled={busy || imageError} onClick={() => onApply(cleanup)}
            className="rounded bg-accent-500 px-3 py-1.5 text-[12px] font-semibold text-on-accent disabled:opacity-50">
            {busy ? 'Applying…' : 'Apply import'}
          </button>
        </footer>
      </div>
    </div>
  )
}
