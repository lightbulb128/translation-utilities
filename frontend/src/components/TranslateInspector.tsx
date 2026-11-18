import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import type { TranslateBubble, TranslatePageDoc } from '../api'
import { BubbleEditor } from './BubbleEditor'
import { BubbleList } from './BubbleList'

type Props = {
  pageId: string | null
  document: TranslatePageDoc | null
  busyBubbleId: string | null
  selectedId: string | null
  onSelectBubble: (id: string) => void
  onReOCR: (bubbleId: string) => void
  onChangeBubble: (id: string, patch: Partial<TranslateBubble>) => void
  onMoveBubble: (id: string, delta: number) => void
  onAddBubble: () => void
  onDeleteBubble: (id?: string) => void
  onPreviousPage: () => string | null
  onNextPage: () => string | null
}

type PendingFocus =
  | { kind: 'delete'; removedId: string; targetId: string | null }
  | { kind: 'page'; pageId: string }

// The border colour is applied per region so the selected field can take the accent
// colour without fighting a base `border-ink-*` utility.
const refineFieldClass =
  'w-full overflow-hidden rounded-md border bg-ink-850 px-2.5 py-2 text-[11px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500'

export function TranslateInspector({
  pageId,
  document,
  busyBubbleId,
  selectedId,
  onSelectBubble,
  onReOCR,
  onChangeBubble,
  onMoveBubble,
  onAddBubble,
  onDeleteBubble,
  onPreviousPage,
  onNextPage,
}: Props) {
  const [refineMode, setRefineMode] = useState(false)
  const pendingFocus = useRef<PendingFocus | null>(null)
  const translationRefs = useRef<Record<string, HTMLTextAreaElement | null>>({})
  const selected = document?.bubbles.find((bubble) => bubble.id === selectedId) ?? null
  const orderedBubbles = [...(document?.bubbles ?? [])].sort((a, b) => a.order - b.order)
  const selectedIndex = orderedBubbles.findIndex((bubble) => bubble.id === selectedId)

  useLayoutEffect(() => {
    if (!refineMode || !document) return
    for (const bubble of [...document.bubbles].sort((a, b) => a.order - b.order)) {
      const textarea = translationRefs.current[bubble.id]
      if (!textarea) continue
      textarea.style.height = 'auto'
      textarea.style.height = `${textarea.scrollHeight}px`
    }
  }, [document, refineMode])

  useEffect(() => {
    const request = pendingFocus.current
    if (!request || !document) return

    if (request.kind === 'page') {
      if (pageId !== request.pageId) return
      const first = [...document.bubbles].sort((a, b) => a.order - b.order)[0]
      if (first) {
        translationRefs.current[first.id]?.focus()
      }
    } else {
      if (document.bubbles.some((bubble) => bubble.id === request.removedId)) return
      if (request.targetId && document.bubbles.some((bubble) => bubble.id === request.targetId)) {
        translationRefs.current[request.targetId]?.focus()
      }
    }

    pendingFocus.current = null
  }, [document, pageId])

  useEffect(() => {
    if (!refineMode || !selectedId) return
    const textarea = translationRefs.current[selectedId]
    // Keep the highlighted field visible when the selection comes from the canvas;
    // `nearest` leaves an already visible field (and the scroll position) alone.
    if (!textarea || window.document.activeElement === textarea) return
    textarea.scrollIntoView({ block: 'nearest' })
  }, [refineMode, selectedId])

  const handleTranslationKeyDown = (
    event: KeyboardEvent<HTMLTextAreaElement>,
    bubbleId: string,
  ) => {
    if (event.key === 'Delete' && event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey) {
      event.preventDefault()
      const bubbleIndex = orderedBubbles.findIndex((bubble) => bubble.id === bubbleId)
      if (bubbleIndex < 0) return
      const target = orderedBubbles[bubbleIndex + 1] ?? orderedBubbles[bubbleIndex - 1] ?? null
      pendingFocus.current = {
        kind: 'delete',
        removedId: bubbleId,
        targetId: target?.id ?? null,
      }
      onDeleteBubble(bubbleId)
      return
    }

    if (!event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return

    const bubbleIndex = orderedBubbles.findIndex((bubble) => bubble.id === bubbleId)
    if (event.key === 'Enter' || event.key === 'ArrowDown') {
      event.preventDefault()
      if (bubbleIndex < 0 || !orderedBubbles.length) return
      const next = orderedBubbles[(bubbleIndex + 1) % orderedBubbles.length]
      onSelectBubble(next.id)
      translationRefs.current[next.id]?.focus()
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (bubbleIndex <= 0) return
      const previous = orderedBubbles[bubbleIndex - 1]
      onSelectBubble(previous.id)
      translationRefs.current[previous.id]?.focus()
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault()
      const nextPageId = onPreviousPage()
      if (nextPageId) pendingFocus.current = { kind: 'page', pageId: nextPageId }
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      const nextPageId = onNextPage()
      if (nextPageId) pendingFocus.current = { kind: 'page', pageId: nextPageId }
    }
  }

  return (
    <aside className="flex h-full w-[330px] shrink-0 flex-col border-l border-ink-800 bg-ink-900">
      <div className="scroll-thin flex-1 overflow-y-auto">
        {document ? (
          <>
            <div className="sticky top-0 z-10 flex items-center justify-between border-b border-ink-800 bg-ink-900 px-4 py-2.5">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">
                {refineMode ? 'Refine translation' : 'Region editor'}
              </span>
              <button
                type="button"
                role="switch"
                aria-checked={refineMode}
                onClick={() => setRefineMode((enabled) => !enabled)}
                className={`rounded border px-2 py-1 text-[10px] ${
                  refineMode
                    ? 'border-accent-500/60 bg-accent-500/10 text-accent-300'
                    : 'border-ink-700 text-ink-300 hover:border-accent-500 hover:text-ink-0'
                }`}
              >
                {refineMode ? 'Exit refine mode' : 'Refine translation'}
              </button>
            </div>
            {refineMode ? (
              orderedBubbles.length ? (
                <ol className="space-y-1 p-3">
                  {orderedBubbles.map((bubble, index) => (
                    <li key={bubble.id} className="flex items-start gap-2">
                      <button
                        type="button"
                        onClick={() => onSelectBubble(bubble.id)}
                        aria-label={`Select region ${index + 1}`}
                        className={`w-6 shrink-0 pt-2 text-right font-mono text-[10px] ${
                          bubble.id === selectedId ? 'font-semibold text-accent-300' : 'text-ink-500'
                        }`}
                      >
                        {index + 1}
                      </button>
                      <textarea
                        ref={(element) => {
                          translationRefs.current[bubble.id] = element
                        }}
                        aria-label={`Translation ${index + 1}`}
                        value={bubble.translation}
                        onFocus={() => onSelectBubble(bubble.id)}
                        onKeyDown={(event) => handleTranslationKeyDown(event, bubble.id)}
                        onChange={(event) =>
                          onChangeBubble(bubble.id, { translation: event.target.value })
                        }
                        rows={1}
                        placeholder="Write the translation"
                        className={`${refineFieldClass} ${
                          bubble.id === selectedId
                            ? 'border-accent-500 bg-accent-500/10 ring-2 ring-accent-500/40'
                            : 'border-ink-700'
                        }`}
                      />
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="p-4 text-[11px] text-ink-500">No text regions on this page.</p>
              )
            ) : (
              <>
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
                  index={selectedIndex}
                  busy={selected ? busyBubbleId === selected.id : false}
                  onChange={(patch) => selected && onChangeBubble(selected.id, patch)}
                  onReOCR={selected ? () => onReOCR(selected.id) : undefined}
                />
              </>
            )}
          </>
        ) : (
          <p className="p-4 text-[11px] text-ink-500">Loading page annotations…</p>
        )}
      </div>
    </aside>
  )
}
