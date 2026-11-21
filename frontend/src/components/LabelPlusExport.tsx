import { FileText, Loader2 } from 'lucide-react'
import { useCallback, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { ConfirmAction } from './ConfirmAction'

export function LabelPlusExport() {
  const [busy, setBusy] = useState(false)
  const [pendingPaths, setPendingPaths] = useState<string[] | null>(null)
  const notify = useStore((state) => state.notify)

  const exportTo = useCallback(
    async (overwrite: boolean) => {
      setBusy(true)
      try {
        const result = await api.exportLabelPlus(overwrite)
        const missing = result.untranslated ? ` · ${result.untranslated} skipped (no translation)` : ''
        notify('info', `Exported ${result.labels} label(s) from ${result.pages} page(s)${missing} · copy in raw/`)
      } catch (cause) {
        notify('error', cause instanceof Error ? cause.message : String(cause))
      } finally {
        setBusy(false)
      }
    },
    [notify],
  )

  const request = useCallback(async () => {
    setBusy(true)
    try {
      const status = await api.labelPlusStatus()
      const existing = [status.exists ? status.path : null, status.copyExists ? status.copy : null].filter(
        (path): path is string => path !== null,
      )
      if (existing.length) {
        setPendingPaths(existing)
      } else {
        await exportTo(false)
      }
    } catch (cause) {
      notify('error', cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [exportTo, notify])

  return (
    <>
      <button
        type="button"
        onClick={() => void request()}
        disabled={busy}
        title="Export LabelPlus .txt"
        className="flex items-center gap-1.5 rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-300 transition hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
      >
        {busy ? <Loader2 size={13} className="animate-spin" /> : <FileText size={13} />}
        Export LabelPlus
      </button>
      {pendingPaths ? (
        <ConfirmAction
          title="Replace existing LabelPlus export?"
          message={
            <>
              {pendingPaths.map((path) => (
                <span key={path} className="block break-all font-mono">
                  {path}
                </span>
              ))}
              already exists. Replacing it overwrites the previous export and its copy in{' '}
              <span className="font-mono">raw/</span>.
            </>
          }
          confirmLabel="Replace"
          onCancel={() => setPendingPaths(null)}
          onConfirm={() => {
            setPendingPaths(null)
            void exportTo(true)
          }}
        />
      ) : null}
    </>
  )
}
