import type { Job, LLMStatus, TranslatePageDoc, TranslatePageInfo, VisionStatus } from '../api'
import { TranslateControls } from './TranslateControls'
import type { PhaseMode, PhaseScope } from './TranslateControls'

type Props = {
  page: TranslatePageInfo
  document: TranslatePageDoc | null
  workSummary: string
  workUsage: { inputTokens: number; outputTokens: number }
  llm: LLMStatus | null
  vision: VisionStatus | null
  selectedModelId: string
  detectorId: string
  ocrModelId: string
  job: Job | null
  contextPages: number
  testingLLM: boolean
  reloadingLLM: boolean
  testMessage: string | null
  saveError: string | null
  onChangeWorkSummary: (summary: string) => void
  onContextPagesChange: (value: number) => void
  onTestLLM: () => void
  onReloadModels: () => void
  onModelChange: (modelId: string) => void
  onDetectorChange: (modelId: string) => void
  onOcrModelChange: (modelId: string) => void
  onDetectCurrent: () => void
  onDetectAll: () => void
  onOcrRun: (scope: PhaseScope, mode: PhaseMode) => void
  onTranslateRun: (scope: PhaseScope, mode: PhaseMode) => void
  ocrPrompt: string
  translationPrompt: string
  onEditOcrPrompt: () => void
  onEditTranslationPrompt: () => void
  canClearDetection: boolean
  canClearTranslation: boolean
  canClearOcr: boolean
  onClearOcr: () => void
  onClearDetection: () => void
  onClearTranslation: () => void
  onChangeDocument: (patch: Partial<TranslatePageDoc>) => void
}

const fieldClass =
  'w-full rounded-md border border-ink-700 bg-ink-850 px-2.5 py-2 text-[11px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500'

export function TranslateLeftPanel({
  page,
  document,
  workSummary,
  workUsage,
  llm,
  vision,
  selectedModelId,
  detectorId,
  ocrModelId,
  job,
  contextPages,
  testingLLM,
  reloadingLLM,
  testMessage,
  saveError,
  onChangeWorkSummary,
  onContextPagesChange,
  onTestLLM,
  onReloadModels,
  onModelChange,
  onDetectorChange,
  onOcrModelChange,
  onDetectCurrent,
  onDetectAll,
  onOcrRun,
  onTranslateRun,
  ocrPrompt,
  translationPrompt,
  onEditOcrPrompt,
  onEditTranslationPrompt,
  canClearDetection,
  canClearTranslation,
  canClearOcr,
  onClearOcr,
  onClearDetection,
  onClearTranslation,
  onChangeDocument,
}: Props) {
  return (
    <aside className="flex h-full w-[320px] shrink-0 flex-col border-r border-ink-800 bg-ink-900">
      <div className="border-b border-ink-800 px-4 py-3">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="truncate text-sm font-semibold text-ink-0">{page.name}</h2>
          <span className="shrink-0 text-[10px] text-ink-500">
            {page.dpi ? `${Math.round(page.dpi)} DPI` : page.mode}
          </span>
        </div>
        <p className="mt-1 font-mono text-[10px] text-ink-500">
          {page.width} × {page.height} · source: raw/
        </p>
        {page.staleSource || page.staleDetection || page.staleTranslation ? (
          <p
            role="status"
            className="mt-2 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-300 light:text-amber-700"
          >
            {page.staleSource ? 'Source image changed since these annotations were saved. ' : ''}
            {page.staleDetection ? 'Vision results use an older prompt. ' : ''}
            {page.staleTranslation ? 'Translation uses an older prompt.' : ''}
          </p>
        ) : null}
        {document?.lastError ? (
          <p
            role="alert"
            className="mt-2 rounded border border-red-500/30 bg-red-500/10 px-2 py-1 text-[10px] text-red-300 light:text-red-700"
          >
            Last AI error: {document.lastError}
          </p>
        ) : null}
        {document ? (
          <p className="mt-2 text-[9px] text-ink-600">
            {document.detectionModel ? `Detect: ${document.detectionModel}` : 'Not detected'}
            {document.translationModel ? ` · Translate: ${document.translationModel}` : ''}
            {document.ocrModel ? ` · OCR: ${document.ocrModel}` : ''}
          </p>
        ) : null}
        {saveError ? (
          <p
            role="alert"
            className="mt-2 rounded border border-red-500/30 bg-red-500/10 px-2 py-1 text-[10px] text-red-300 light:text-red-700"
          >
            Page operation failed: {saveError}
          </p>
        ) : null}
      </div>

      <div className="scroll-thin flex-1 overflow-y-auto">
        <TranslateControls
          llm={llm}
          vision={vision}
          selectedModelId={selectedModelId}
          detectorId={detectorId}
          ocrModelId={ocrModelId}
          job={job}
          contextPages={contextPages}
          testing={testingLLM}
          reloading={reloadingLLM}
          testMessage={testMessage}
          onTest={onTestLLM}
          onReload={onReloadModels}
          onModelChange={onModelChange}
          onDetectorChange={onDetectorChange}
          onOcrModelChange={onOcrModelChange}
          onContextPagesChange={onContextPagesChange}
          onDetectCurrent={onDetectCurrent}
          onDetectAll={onDetectAll}
          onOcrRun={onOcrRun}
          canClearOcr={canClearOcr}
          onClearOcr={onClearOcr}
          onTranslateRun={onTranslateRun}
          ocrPrompt={ocrPrompt}
          translationPrompt={translationPrompt}
          onEditOcrPrompt={onEditOcrPrompt}
          onEditTranslationPrompt={onEditTranslationPrompt}
          canClearDetection={canClearDetection}
          canClearTranslation={canClearTranslation}
          onClearDetection={onClearDetection}
          onClearTranslation={onClearTranslation}
        />
        <section className="space-y-2 border-b border-ink-800 px-4 py-3">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">Work context</h3>
          <label className="block space-y-1">
            <span className="text-[10px] text-ink-400">Summary</span>
            <textarea
              value={workSummary}
              onChange={(event) => onChangeWorkSummary(event.target.value)}
              rows={8}
              placeholder="Summarize the story and context for the entire work"
              className={`${fieldClass} min-h-36 resize-y`}
            />
          </label>
          <p className="text-[9px] text-ink-600">
            Usage: {workUsage.inputTokens.toLocaleString()} input · {workUsage.outputTokens.toLocaleString()} output
            tokens
          </p>
        </section>
        {document ? (
          <section className="space-y-2 border-b border-ink-800 px-4 py-3">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">Page context</h3>
            <label className="block space-y-1">
              <span className="text-[10px] text-ink-400">Summary</span>
              <textarea
                value={document.summary}
                onChange={(event) => onChangeDocument({ summary: event.target.value })}
                rows={3}
                placeholder="Optional notes about this page"
                className={`${fieldClass} resize-y`}
              />
            </label>
          </section>
        ) : null}
      </div>
    </aside>
  )
}
