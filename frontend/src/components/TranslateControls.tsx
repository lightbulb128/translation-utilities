import { Eraser, Eye, Languages, Loader2, RefreshCw, RotateCw, ScanText } from 'lucide-react'
import type { Job, LLMStatus, VisionModelOption, VisionStatus } from '../api'

type Props = {
  llm: LLMStatus | null
  vision: VisionStatus | null
  selectedModelId: string
  detectorId: string
  ocrModelId: string
  job: Job | null
  contextPages: number
  testing: boolean
  reloading: boolean
  testMessage: string | null
  onTest: () => void
  onReload: () => void
  onModelChange: (modelId: string) => void
  onDetectorChange: (modelId: string) => void
  onOcrModelChange: (modelId: string) => void
  onContextPagesChange: (value: number) => void
  onDetectCurrent: () => void
  onDetectAll: () => void
  onOcrCurrent: () => void
  onOcrAll: () => void
  onTranslateCurrent: () => void
  onTranslateAll: () => void
  canClearDetection: boolean
  canClearTranslation: boolean
  canClearOcr: boolean
  onClearOcr: () => void
  onClearDetection: () => void
  onClearTranslation: () => void
}

const selectClass =
  'w-full rounded border border-ink-700 bg-ink-850 px-2 py-1.5 text-[10px] text-ink-0 outline-none focus:border-accent-500 disabled:opacity-40'
const actionClass =
  'flex items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-2 text-[10px] font-medium text-ink-300 hover:border-accent-500 hover:text-ink-0 disabled:opacity-40'
const primaryClass =
  'flex items-center justify-center gap-1.5 rounded-md bg-accent-500 px-2 py-2 text-[10px] font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40'
const clearClass =
  'flex w-full items-center justify-center gap-1.5 rounded-md border border-ink-700 px-2 py-1.5 text-[10px] text-ink-400 hover:border-red-500/60 hover:text-red-300 disabled:opacity-40 light:hover:text-red-700'

export function TranslateControls({
  llm,
  vision,
  selectedModelId,
  detectorId,
  ocrModelId,
  job,
  contextPages,
  testing,
  reloading,
  testMessage,
  onTest,
  onReload,
  onModelChange,
  onDetectorChange,
  onOcrModelChange,
  onContextPagesChange,
  onDetectCurrent,
  onDetectAll,
  onOcrCurrent,
  onOcrAll,
  onTranslateCurrent,
  onTranslateAll,
  canClearDetection,
  canClearTranslation,
  canClearOcr,
  onClearOcr,
  onClearDetection,
  onClearTranslation,
}: Props) {
  const busy = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  const detector = findOption(vision?.detectors, detectorId)
  const recognizer = findOption(vision?.ocrModels, ocrModelId)
  const llmReady = Boolean(llm?.configured && selectedModelId)
  const detectReady = detectorId === 'llm' ? llmReady : Boolean(detector?.available)
  const ocrReady = ocrModelId === 'llm' ? llmReady : Boolean(recognizer?.available)
  const translateReady = llmReady && !busy && !testing

  return (
    <>
      <section className="space-y-3 border-b border-ink-800 px-4 py-3">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">Bubble detection</h3>
          <p className="mt-1 text-[10px] text-ink-500">
            {vision ? `${vision.device.toUpperCase()} · ${vision.modelDir}` : 'Local layout model'}
          </p>
        </div>
        <label className="block space-y-1">
          <span className="text-[10px] text-ink-400">Layout model</span>
          <select
            value={detectorId}
            onChange={(event) => onDetectorChange(event.target.value)}
            disabled={busy || !vision?.detectors.length}
            className={selectClass}
          >
            {(vision?.detectors ?? []).map((option) => (
              <option key={option.id} value={option.id} disabled={!option.available && option.id !== 'llm'}>
                {describe(option)}
              </option>
            ))}
            {!vision?.detectors.length ? <option value="">No detectors available</option> : null}
          </select>
        </label>
        {detector && detector.id !== 'llm' && detector.detail ? (
          <p className="text-[9px] text-ink-500">{detector.detail}</p>
        ) : null}
        {detectorId === 'llm' ? (
          <p className="text-[9px] text-ink-500">Uses the translation model selected below as a vision model.</p>
        ) : null}
        <div className="grid grid-cols-2 gap-2">
          <button type="button" onClick={onDetectCurrent} disabled={!detectReady || busy || testing} className={actionClass}>
            <Eye size={12} /> This page
          </button>
          <button
            type="button"
            onClick={onDetectAll}
            disabled={!detectReady || busy || testing}
            title="Find text areas on every page"
            className={actionClass}
          >
            <Eye size={12} /> All pages
          </button>
        </div>
        {canClearDetection ? (
          <button type="button" onClick={onClearDetection} disabled={busy} className={clearClass}>
            <Eraser size={12} /> Clear detection
          </button>
        ) : null}
      </section>

      <section className="space-y-3 border-b border-ink-800 px-4 py-3">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">OCR</h3>
          <p className="mt-1 text-[10px] text-ink-500">Reads the detected text areas.</p>
        </div>
        <label className="block space-y-1">
          <span className="text-[10px] text-ink-400">OCR model</span>
          <select
            value={ocrModelId}
            onChange={(event) => onOcrModelChange(event.target.value)}
            disabled={busy || !vision?.ocrModels.length}
            className={selectClass}
          >
            {(vision?.ocrModels ?? []).map((option) => (
              <option key={option.id} value={option.id} disabled={!option.available && option.id !== 'llm'}>
                {describe(option)}
              </option>
            ))}
            {!vision?.ocrModels.length ? <option value="">No OCR models available</option> : null}
          </select>
        </label>
        {recognizer && recognizer.id !== 'llm' && recognizer.detail ? (
          <p className="text-[9px] text-ink-500">{recognizer.detail}</p>
        ) : null}
        {ocrModelId === 'llm' ? (
          <p className="text-[9px] text-ink-500">Uses the translation model selected below as a vision model.</p>
        ) : null}
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={onOcrCurrent}
            disabled={!ocrReady || busy || testing}
            title="Read every region on this page that has no text yet"
            className={actionClass}
          >
            <ScanText size={12} /> This page
          </button>
          <button
            type="button"
            onClick={onOcrAll}
            disabled={!ocrReady || busy || testing}
            title="Read every region on every page that has no text yet"
            className={actionClass}
          >
            <ScanText size={12} /> All pages
          </button>
        </div>
        {canClearOcr ? (
          <button type="button" onClick={onClearOcr} disabled={busy} className={clearClass}>
            <Eraser size={12} /> Clear OCR text
          </button>
        ) : null}
      </section>

      <section className="space-y-3 border-b border-ink-800 px-4 py-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">Translation</h3>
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
              disabled={!llmReady || testing || busy}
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
            className={selectClass}
          >
            {!llm?.models.length ? <option value="">No models found in models.json</option> : null}
            {llm?.models.map((model) => (
              <option key={model.id} value={model.id}>{model.id} · {model.model}</option>
            ))}
          </select>
        </label>
        {testMessage ? <p role="status" className="text-[10px] text-ink-400">{testMessage}</p> : null}
        <div className="grid grid-cols-2 gap-2">
          <button type="button" onClick={onTranslateCurrent} disabled={!translateReady}
            title="Translate regions with original text and no translation; existing translations are kept"
            className={primaryClass}>
            <Languages size={12} /> This page
          </button>
          <button
            type="button"
            onClick={onTranslateAll}
            disabled={!translateReady}
            title="Translate every page that has no translation yet"
            className={primaryClass}
          >
            <Languages size={12} /> All pages
          </button>
        </div>
        {canClearTranslation ? (
          <button type="button" onClick={onClearTranslation} disabled={busy} className={clearClass}>
            <Eraser size={12} /> Clear translations
          </button>
        ) : null}
        <label className="flex items-center justify-between gap-2 text-[10px] text-ink-400">
          Previous pages used as translation context
          <input
            type="number"
            min={0}
            max={50}
            value={contextPages}
            onChange={(event) =>
              onContextPagesChange(Math.max(0, Math.min(50, Number(event.target.value) || 0)))
            }
            className="w-14 rounded border border-ink-700 bg-ink-850 px-2 py-1 text-right font-mono text-[11px] text-ink-0 outline-none focus:border-accent-500"
          />
        </label>
      </section>
    </>
  )
}

function findOption(options: VisionModelOption[] | undefined, id: string): VisionModelOption | null {
  return options?.find((option) => option.id === id) ?? null
}

function describe(option: VisionModelOption): string {
  if (option.id === 'llm') return option.label
  return `${option.label}${option.available ? '' : ' (unavailable)'}`
}
