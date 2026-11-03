import type { ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'

type Props = {
  title: string
  message: ReactNode
  confirmLabel: string
  onCancel: () => void
  onConfirm: () => void
}

export function ConfirmAction({ title, message, confirmLabel, onCancel, onConfirm }: Props) {
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 backdrop-blur-sm">
      <div className="w-[420px] rounded-xl border border-ink-700 bg-ink-900 p-5 shadow-2xl">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 rounded-lg bg-amber-500/15 p-2 text-amber-400 light:text-amber-600">
            <AlertTriangle size={18} />
          </span>
          <div>
            <h2 className="text-sm font-semibold text-ink-0">{title}</h2>
            <p className="mt-1 text-[12px] leading-relaxed text-ink-400">{message}</p>
          </div>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-md border border-ink-700 px-3 py-1.5 text-[12px] text-ink-300 hover:border-ink-500 hover:text-ink-0"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="rounded-md bg-amber-500 px-3 py-1.5 text-[12px] font-semibold text-amber-950 hover:bg-amber-400"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
