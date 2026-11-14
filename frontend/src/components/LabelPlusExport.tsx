import { FileText, Loader2 } from 'lucide-react'
import { useCallback, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { ConfirmAction } from './ConfirmAction'

export function LabelPlusExport() {
  const [busy, setBusy] = useState(false)
  const [pendingPath, setPendingPath] = useState<string | null>(null)
  const notify = useStore((state) => state.notify)

  const exportTo = useCallback(
    async (overwrite: boolean) => {
      setBusy(true)
      try {
        const result = await api.exportLabelPlus(overwrite)
        const missing = result.untranslated ? ` · ${result.untranslated} skipped (no translation)` : ''
        notify('info', `Exported ${result.labels} label(s) from ${result.pages} page(s)${missing}`)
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
      if (status.exists) {
        setPendingPath(status.path)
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
      {pendingPath ? (
        <ConfirmAction
          title="Replace existing LabelPlus export?"
          message={
            <>
              <span className="break-all font-mono">{pendingPath}</span> already exists. Replacing it overwrites the
              previous export.
            </>
          }
          confirmLabel="Replace"
          onCancel={() => setPendingPath(null)}
          onConfirm={() => {
            setPendingPath(null)
            void exportTo(true)
          }}
        />
      ) : null}
    </>
  )
}
