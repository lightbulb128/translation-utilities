import { Eraser, Eye, Languages, Loader2, RefreshCw, RotateCw } from 'lucide-react'
import type { Job, LLMStatus } from '../api'

type Props = {
  llm: LLMStatus | null
  selectedModelId: string
  job: Job | null
  contextPages: number
  testing: boolean
  reloading: boolean
  testMessage: string | null
  onTest: () => void
  onReload: () => void
  onModelChange: (modelId: string) => void
  onContextPagesChange: (value: number) => void
  onDetectCurrent: () => void
  onDetectAll: () => void
  onTranslateCurrent: () => void
  onTranslateAll: () => void
  canClearDetection: boolean
  canClearTranslation: boolean
  onClearDetection: () => void
  onClearTranslation: () => void
}

export function TranslateControls({
  llm,
  selectedModelId,
  job,
  contextPages,
  testing,
  reloading,
  testMessage,
  onTest,
  onReload,
  onModelChange,
  onContextPagesChange,
  onDetectCurrent,
  onDetectAll,
  onTranslateCurrent,
  onTranslateAll,
  canClearDetection,
  canClearTranslation,
  onClearDetection,
  onClearTranslation,
}: Props) {
  const busy = Boolean(job && (job.status === 'queued' || job.status === 'running'))

  return (
    <section className="space-y-3 border-b border-ink-800 px-4 py-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">AI assistance</h3>
          <p className="mt-1 truncate text-[10px] text-ink-500">
            {llm?.configured ? `${llm.models.length} model(s) available` : 'Add model entries to models.json'}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={onReload}
            disabled={reloading || testing || busy}
            title="Re-read models.json"
            className="flex items-center gap-1 rounded border border-ink-700 px-2 py-1 text-[10px] text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
          >
            {reloading ? <Loader2 size={11} className="animate-spin" /> : <RotateCw size={11} />}
            Reload
          </button>
          <button
            type="button"
            onClick={onTest}
            disabled={!llm?.configured || !selectedModelId || testing || busy}
            className="flex items-center gap-1 rounded border border-ink-700 px-2 py-1 text-[10px] text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
          >
            {testing ? <Loader2 size={11} className="animate-spin" /> : <RefreshCw size={11} />}
            Test
          </button>
        </div>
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
          title="Detect every page that has no regions or summary yet"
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
          title="Translate every page that has no translation yet"
          className="flex items-center justify-center gap-1.5 rounded-md bg-accent-500 px-2 py-2 text-[10px] font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40"
        >
          <Languages size={12} /> Translate all
        </button>
      </div>
      {canClearDetection || canClearTranslation ? (
        <div className="flex gap-2">
          {canClearDetection ? (
            <button
              type="button"
              onClick={onClearDetection}
              disabled={busy}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-1.5 text-[10px] text-ink-400 hover:border-red-500/60 hover:text-red-300 disabled:opacity-40 light:hover:text-red-700"
            >
              <Eraser size={12} /> Clear detection
            </button>
          ) : null}
          {canClearTranslation ? (
            <button
              type="button"
              onClick={onClearTranslation}
              disabled={busy}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-1.5 text-[10px] text-ink-400 hover:border-red-500/60 hover:text-red-300 disabled:opacity-40 light:hover:text-red-700"
            >
              <Eraser size={12} /> Clear translations
            </button>
          ) : null}
        </div>
      ) : null}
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
    </section>
  )
}
