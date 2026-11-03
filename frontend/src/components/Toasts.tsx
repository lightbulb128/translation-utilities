import { AlertCircle, CheckCircle2, X } from 'lucide-react'
import { useEffect } from 'react'
import { useStore } from '../store'

export function Toasts() {
  const toasts = useStore((state) => state.toasts)
  const dismiss = useStore((state) => state.dismiss)

  return (
    <div className="pointer-events-none fixed left-1/2 top-16 z-50 flex w-[420px] max-w-[90vw] -translate-x-1/2 flex-col gap-2">
      {toasts.map((toast) => (
        <Toast key={toast.id} id={toast.id} kind={toast.kind} message={toast.message} onDismiss={dismiss} />
      ))}
    </div>
  )
}

function Toast({
  id,
  kind,
  message,
  onDismiss,
}: {
  id: number
  kind: 'error' | 'info'
  message: string
  onDismiss: (id: number) => void
}) {
  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(id), kind === 'error' ? 8000 : 3500)
    return () => window.clearTimeout(timer)
  }, [id, kind, onDismiss])

  const tone =
    kind === 'error'
      ? 'border-red-500/40 bg-red-500/10 text-red-200 light:text-red-700'
      : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100 light:text-emerald-700'

  return (
    <div
      className={`pointer-events-auto flex items-start gap-2 rounded-lg border px-3 py-2 text-[12px] shadow-2xl backdrop-blur ${tone}`}
    >
      {kind === 'error' ? <AlertCircle size={14} className="mt-0.5 shrink-0" /> : <CheckCircle2 size={14} className="mt-0.5 shrink-0" />}
      <span className="flex-1 leading-snug">{message}</span>
      <button type="button" onClick={() => onDismiss(id)} className="shrink-0 opacity-60 hover:opacity-100">
        <X size={13} />
      </button>
    </div>
  )
}
