import type { Job, LLMStatus, TranslateBubble, TranslatePageDoc, TranslatePageInfo } from '../api'
import { BubbleEditor } from './BubbleEditor'
import { BubbleList } from './BubbleList'
import { LabelPlusExport } from './LabelPlusExport'
import { TranslateControls } from './TranslateControls'

type Props = {
  page: TranslatePageInfo
  document: TranslatePageDoc | null
  workSummary: string
  workUsage: { inputTokens: number; outputTokens: number }
  llm: LLMStatus | null
  selectedModelId: string
  job: Job | null
  contextPages: number
  testingLLM: boolean
  testMessage: string | null
  busyBubbleId: string | null
  selectedId: string | null
  saveError: string | null
  onSelectBubble: (id: string) => void
  onChangeWorkSummary: (summary: string) => void
  onContextPagesChange: (value: number) => void
  onTestLLM: () => void
  onModelChange: (modelId: string) => void
  onDetectCurrent: () => void
  onDetectAll: () => void
  onTranslateCurrent: () => void
  onTranslateAll: () => void
  onCancelJob: () => void
  onRetryJob: () => void
  onReOCR: (bubbleId: string) => void
  onChangeDocument: (patch: Partial<TranslatePageDoc>) => void
  onChangeBubble: (id: string, patch: Partial<TranslateBubble>) => void
  onMoveBubble: (id: string, delta: number) => void
  onAddBubble: () => void
  onDeleteBubble: () => void
}

const fieldClass =
  'w-full rounded-md border border-ink-700 bg-ink-850 px-2.5 py-2 text-[11px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500'

export function TranslateInspector({
  page,
  document,
  workSummary,
  workUsage,
  llm,
  selectedModelId,
  job,
  contextPages,
  testingLLM,
  testMessage,
  busyBubbleId,
  selectedId,
  saveError,
  onSelectBubble,
  onChangeWorkSummary,
  onContextPagesChange,
  onTestLLM,
  onModelChange,
  onDetectCurrent,
  onDetectAll,
  onTranslateCurrent,
  onTranslateAll,
  onCancelJob,
  onRetryJob,
  onReOCR,
  onChangeDocument,
  onChangeBubble,
  onMoveBubble,
  onAddBubble,
  onDeleteBubble,
}: Props) {
  const selected = document?.bubbles.find((bubble) => bubble.id === selectedId) ?? null

  return (
    <aside className="flex h-full w-[330px] shrink-0 flex-col border-l border-ink-800 bg-ink-900">
      <div className="border-b border-ink-800 px-4 py-3">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="truncate text-sm font-semibold text-ink-0">{page.name}</h2>
          <span className="shrink-0 text-[10px] text-ink-500">{page.dpi ? `${Math.round(page.dpi)} DPI` : page.mode}</span>
        </div>
        <p className="mt-1 font-mono text-[10px] text-ink-500">
          {page.width} × {page.height} · source: raw/
        </p>
        {page.staleSource || page.staleDetection || page.staleTranslation ? (
          <p role="status" className="mt-2 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[10px] text-amber-300 light:text-amber-700">
            {page.staleSource ? 'Source image changed since these annotations were saved. ' : ''}
            {page.staleDetection ? 'Vision results use an older prompt. ' : ''}
            {page.staleTranslation ? 'Translation uses an older prompt.' : ''}
          </p>
        ) : null}
        {document?.lastError ? (
          <p role="alert" className="mt-2 rounded border border-red-500/30 bg-red-500/10 px-2 py-1 text-[10px] text-red-300 light:text-red-700">
            Last AI error: {document.lastError}
          </p>
        ) : null}
        {document ? (
          <p className="mt-2 text-[9px] text-ink-600">
            {document.detectionModel ? `Detect: ${document.detectionModel} · ${document.detectionPromptVersion}` : 'Not detected'}
            {document.translationModel ? ` · Translate: ${document.translationModel} · ${document.translationPromptVersion}` : ''}
            {document.ocrModel ? ` · OCR: ${document.ocrModel} · ${document.ocrPromptVersion}` : ''}
          </p>
        ) : null}
        <p className="mt-2 text-[10px] leading-relaxed text-ink-500">
          Manual annotation is ready. Image detection and automatic translation will be added in a later phase.
        </p>
        {saveError ? (
          <p role="alert" className="mt-2 rounded border border-red-500/30 bg-red-500/10 px-2 py-1 text-[10px] text-red-300 light:text-red-700">
            Page operation failed: {saveError}
          </p>
        ) : null}
      </div>

      <div className="scroll-thin flex-1 overflow-y-auto">
        <TranslateControls
          llm={llm}
          selectedModelId={selectedModelId}
          job={job}
          contextPages={contextPages}
          testing={testingLLM}
          testMessage={testMessage}
          onTest={onTestLLM}
          onModelChange={onModelChange}
          onContextPagesChange={onContextPagesChange}
          onDetectCurrent={onDetectCurrent}
          onDetectAll={onDetectAll}
          onTranslateCurrent={onTranslateCurrent}
          onTranslateAll={onTranslateAll}
          onCancel={onCancelJob}
          onRetry={onRetryJob}
        />
        <LabelPlusExport />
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
            Usage: {workUsage.inputTokens.toLocaleString()} input · {workUsage.outputTokens.toLocaleString()} output tokens
          </p>
        </section>
        {document ? (
          <>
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

            <BubbleList
              bubbles={document.bubbles}
              selectedId={selectedId}
              onSelect={onSelectBubble}
              onMove={onMoveBubble}
              onAdd={onAddBubble}
              onDelete={onDeleteBubble}
            />
            <BubbleEditor
              bubble={selected}
              busy={selected ? busyBubbleId === selected.id : false}
              onChange={(patch) => selected && onChangeBubble(selected.id, patch)}
              onReOCR={selected ? () => onReOCR(selected.id) : undefined}
            />
          </>
        ) : (
          <p className="p-4 text-[11px] text-ink-500">Loading page annotations…</p>
        )}
      </div>
    </aside>
  )
}
