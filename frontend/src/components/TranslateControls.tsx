import { Eye, Languages, Loader2, RefreshCw, X } from 'lucide-react'
import type { Job, LLMStatus } from '../api'

type Props = {
  llm: LLMStatus | null
  selectedModelId: string
  job: Job | null
  contextPages: number
  testing: boolean
  testMessage: string | null
  onTest: () => void
  onModelChange: (modelId: string) => void
  onContextPagesChange: (value: number) => void
  onDetectCurrent: () => void
  onDetectAll: () => void
  onTranslateCurrent: () => void
  onTranslateAll: () => void
  onCancel: () => void
  onRetry: () => void
}

export function TranslateControls({
  llm,
  selectedModelId,
  job,
  contextPages,
  testing,
  testMessage,
  onTest,
  onModelChange,
  onContextPagesChange,
  onDetectCurrent,
  onDetectAll,
  onTranslateCurrent,
  onTranslateAll,
  onCancel,
  onRetry,
}: Props) {
  const busy = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  const progress = job && job.total > 0 ? Math.round((job.done / job.total) * 100) : 0
  const failedPageIds = job?.result?.failedPageIds
  const canRetry = Array.isArray(failedPageIds) && failedPageIds.length > 0
  const errors = job?.errors.filter((error) => !error.startsWith('Traceback')) ?? []

  return (
    <section className="space-y-3 border-b border-ink-800 px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">AI assistance</h3>
          <p className="mt-1 text-[10px] text-ink-500">
            {llm?.configured ? `${llm.models.length} model(s) available` : 'Add model entries to models.json'}
          </p>
        </div>
        <button
          type="button"
          onClick={onTest}
          disabled={!llm?.configured || !selectedModelId || testing || busy}
          className="flex shrink-0 items-center gap-1 rounded border border-ink-700 px-2 py-1 text-[10px] text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
        >
          {testing ? <Loader2 size={11} className="animate-spin" /> : <RefreshCw size={11} />}
          Test
        </button>
      </div>
      <label className="block space-y-1">
        <span className="text-[10px] text-ink-400">Model</span>
        <select
          value={selectedModelId}
          onChange={(event) => onModelChange(event.target.value)}
          disabled={!llm?.models.length || busy || testing}
          className="w-full rounded border border-ink-700 bg-ink-850 px-2 py-1.5 text-[10px] text-ink-0 outline-none focus:border-accent-500 disabled:opacity-40"
        >
          {!llm?.models.length ? <option value="">No models found in models.json</option> : null}
          {llm?.models.map((model) => (
            <option key={model.id} value={model.id}>{model.id} · {model.model}</option>
          ))}
        </select>
      </label>
      {testMessage ? <p role="status" className="text-[10px] text-ink-400">{testMessage}</p> : null}

      <div className="grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={onDetectCurrent}
          disabled={!llm?.configured || !selectedModelId || busy || testing}
          className="flex items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-2 text-[10px] font-medium text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
        >
          <Eye size={12} /> Detect this page
        </button>
        <button
          type="button"
          onClick={onDetectAll}
          disabled={!llm?.configured || !selectedModelId || busy || testing}
          className="flex items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-2 text-[10px] font-medium text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
        >
          <Eye size={12} /> Detect all
        </button>
        <button
          type="button"
          onClick={onTranslateCurrent}
          disabled={!llm?.configured || !selectedModelId || busy || testing}
          className="flex items-center justify-center gap-1.5 rounded-md bg-accent-500 px-2 py-2 text-[10px] font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40"
        >
          <Languages size={12} /> Translate this page
        </button>
        <button
          type="button"
          onClick={onTranslateAll}
          disabled={!llm?.configured || !selectedModelId || busy || testing}
          className="flex items-center justify-center gap-1.5 rounded-md bg-accent-500 px-2 py-2 text-[10px] font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40"
        >
          <Languages size={12} /> Translate all
        </button>
      </div>
      <label className="flex items-center justify-between gap-2 text-[10px] text-ink-400">
        Previous pages used as translation context
        <input
          type="number"
          min={0}
          max={50}
          value={contextPages}
          onChange={(event) => onContextPagesChange(Math.max(0, Math.min(50, Number(event.target.value) || 0)))}
          className="w-14 rounded border border-ink-700 bg-ink-850 px-2 py-1 text-right font-mono text-[11px] text-ink-0 outline-none focus:border-accent-500"
        />
      </label>

      {job ? (
        <div className="rounded-md border border-ink-700 bg-ink-850 px-2.5 py-2">
          <div className="flex items-center gap-2">
            {busy ? <Loader2 size={12} className="animate-spin text-accent-400" /> : null}
            <span className="min-w-0 flex-1 truncate text-[10px] font-medium text-ink-300">
              {job.message || job.kind}
            </span>
            {busy ? (
              <button
                type="button"
                onClick={onCancel}
                aria-label="Cancel AI job"
                className="grid h-5 w-5 shrink-0 place-items-center rounded text-ink-400 hover:bg-ink-700 hover:text-ink-0"
              >
                <X size={12} />
              </button>
            ) : null}
          </div>
          {busy ? (
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-ink-700">
              <div className="h-full bg-accent-500 transition-all" style={{ width: `${Math.max(3, progress)}%` }} />
            </div>
          ) : null}
          {errors.length ? (
            <ul className="mt-2 max-h-20 space-y-1 overflow-y-auto text-[9px] text-red-300 light:text-red-700">
              {errors.slice(0, 5).map((error, index) => <li key={`${index}-${error}`}>{error}</li>)}
              {errors.length > 5 ? <li>and {errors.length - 5} more error(s)</li> : null}
            </ul>
          ) : null}
          {canRetry && !busy ? (
            <button type="button" onClick={onRetry} className="mt-2 text-[10px] font-medium text-accent-400 hover:text-ink-0">
              Retry failed pages
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  )
}
