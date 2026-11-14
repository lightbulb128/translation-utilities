import { useEffect, useState } from 'react'
import { AlertCircle, CheckCircle2, Clock, Loader2, RefreshCw, X } from 'lucide-react'
import type { Job } from '../api'

type Props = {
  job: Job | null
  /** Keep the bar visible after the job finishes so its message can be read. */
  keepResult?: boolean
  onCancel?: () => void
  onRetry?: () => void
  canRetry?: boolean
  onDismiss?: () => void
}

export function JobBar({ job, keepResult = false, onCancel, onRetry, canRetry = false, onDismiss }: Props) {
  const running = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  const [now, setNow] = useState(() => Date.now())
  const jobId = job?.id

  useEffect(() => {
    if (!jobId || !running) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [jobId, running])

  if (!job || (!running && !keepResult)) return null

  const failed = job.status === 'error' || job.status === 'cancelled'
  const percent = job.total > 0 ? Math.round((job.done / job.total) * 100) : 0
  const errors = job.errors.filter((error) => !error.startsWith('Traceback'))
  const elapsed = Math.max(0, Math.floor((job.finished ?? now / 1000) - job.created))

  return (
    <div
      className="fixed inset-x-0 top-[3.25rem] z-40 border-y border-ink-800 bg-ink-900 shadow-xl"
      role="status"
    >
      <div className="flex items-center gap-3 px-3 py-1.5">
        <span
          className={`flex items-center gap-1.5 text-[10px] tracking-wide ${
            running ? 'w-[190px] shrink-0' : 'min-w-0 flex-1'
          } ${failed ? 'text-red-300 light:text-red-700' : 'text-accent-400'}`}
        >
          {running ? (
            <Loader2 size={11} className="shrink-0 animate-spin" />
          ) : failed ? (
            <AlertCircle size={11} className="shrink-0" />
          ) : (
            <CheckCircle2 size={11} className="shrink-0" />
          )}
          <span className="truncate">{job.message || job.kind}</span>
        </span>
        {running ? (
          <>
            <div className="h-1 flex-1 overflow-hidden rounded-full bg-ink-800">
              <div
                className="h-full rounded-full bg-accent-500 transition-all"
                style={{ width: `${Math.max(3, percent)}%` }}
              />
            </div>
            <span className="w-[120px] truncate text-right text-[10px] text-ink-400">
              {job.current ?? `${job.done}/${job.total}`}
            </span>
            {job.stream ? (
              <span
                className={`shrink-0 font-mono text-[10px] tabular-nums ${
                  job.stream.result ? 'text-emerald-300 light:text-emerald-700' : 'text-ink-500'
                }`}
                title={`streaming · ${job.stream.chars.toLocaleString()} chars · ${job.stream.seconds.toFixed(1)}s`}
              >
                ~{formatTokens(job.stream.tokens)} tok {job.stream.result ? '· <result>' : '· …'}
              </span>
            ) : null}
            <span
              className="flex w-[54px] shrink-0 items-center justify-end gap-1 font-mono text-[10px] tabular-nums text-ink-400"
              title="Elapsed time"
            >
              <Clock size={10} className="shrink-0" />
              {formatDuration(elapsed)}
            </span>
            {onCancel ? (
              <button
                type="button"
                onClick={onCancel}
                className="shrink-0 rounded border border-ink-700 px-1.5 py-0.5 text-[10px] text-ink-300 hover:border-red-500 hover:text-red-300"
              >
                Cancel
              </button>
            ) : null}
          </>
        ) : null}
        {!running ? (
          <span
            className="flex shrink-0 items-center gap-1 font-mono text-[10px] tabular-nums text-ink-500"
            title="Total duration"
          >
            <Clock size={10} className="shrink-0" />
            {formatDuration(elapsed)}
          </span>
        ) : null}
        {!running && canRetry && onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="flex shrink-0 items-center gap-1 rounded border border-ink-700 px-1.5 py-0.5 text-[10px] text-ink-300 hover:border-accent-500 hover:text-ink-0"
          >
            <RefreshCw size={10} /> Retry failed
          </button>
        ) : null}
        {!running && onDismiss ? (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss job status"
            className="grid h-5 w-5 shrink-0 place-items-center rounded text-ink-500 hover:bg-ink-700 hover:text-ink-0"
          >
            <X size={12} />
          </button>
        ) : null}
      </div>
      {!running && errors.length ? (
        <ul className="scroll-thin max-h-16 space-y-0.5 overflow-y-auto border-t border-ink-800 px-3 py-1 text-[9px] text-red-300 light:text-red-700">
          {errors.slice(0, 5).map((error, index) => (
            <li key={`${index}-${error}`}>{error}</li>
          ))}
          {errors.length > 5 ? <li>and {errors.length - 5} more error(s)</li> : null}
        </ul>
      ) : null}
    </div>
  )
}

function formatTokens(tokens: number) {
  return tokens >= 1000 ? `${(tokens / 1000).toFixed(1)}k` : String(tokens)
}

function formatDuration(totalSeconds: number) {
  const seconds = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}
