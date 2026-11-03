import { FileText, Loader2 } from 'lucide-react'
import { useCallback, useState } from 'react'
import { api, type LabelPlusExport as LabelPlusResult } from '../api'

export function LabelPlusExport() {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pendingPath, setPendingPath] = useState<string | null>(null)

  const exportTo = useCallback(async (overwrite: boolean) => {
    setBusy(true)
    setError(null)
    setMessage(null)
    try {
      const result: LabelPlusResult = await api.exportLabelPlus(overwrite)
      const missing = result.untranslated ? ` · ${result.untranslated} without translation` : ''
      setMessage(`Exported ${result.labels} label(s) from ${result.pages} page(s)${missing} → ${result.path}`)
      setPendingPath(null)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [])

  const request = useCallback(async () => {
    setBusy(true)
    setError(null)
    setMessage(null)
    setPendingPath(null)
    try {
      const status = await api.labelPlusStatus()
      if (status.exists) {
        setPendingPath(status.path)
      } else {
        await exportTo(false)
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [exportTo])

  return (
    <section className="space-y-2 border-b border-ink-800 px-4 py-3">
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">Export</h3>
      <button
        type="button"
        onClick={() => void request()}
        disabled={busy}
        className="flex w-full items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-2 text-[10px] font-medium text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
      >
        {busy ? <Loader2 size={12} className="animate-spin" /> : <FileText size={12} />}
        LabelPlus .txt
      </button>
      <p className="text-[9px] leading-relaxed text-ink-600">
        Every page in natural order, with the raw/ filename as its heading: relative top-center coordinates,
        1 for inside bubble, 2 for outside bubble, then the translated text.
      </p>
      {pendingPath ? (
        <div className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[10px] text-amber-300 light:text-amber-700">
          <p className="break-all font-mono">{pendingPath}</p>
          <p className="mt-1">already exists. Replace it?</p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              onClick={() => void exportTo(true)}
              disabled={busy}
              className="rounded bg-amber-500 px-2 py-1 text-[10px] font-semibold text-amber-950 hover:bg-amber-400 disabled:opacity-40"
            >
              Replace
            </button>
            <button
              type="button"
              onClick={() => setPendingPath(null)}
              className="rounded border border-ink-700 px-2 py-1 text-[10px] text-ink-300 hover:border-ink-500 hover:text-ink-0"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {message ? <p role="status" className="break-all text-[10px] text-ink-400">{message}</p> : null}
      {error ? <p role="alert" className="break-words text-[10px] text-red-300 light:text-red-700">{error}</p> : null}
    </section>
  )
}
