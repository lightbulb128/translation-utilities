import type { TranslateBubble, TranslatePageDoc } from '../api'
import { BubbleEditor } from './BubbleEditor'
import { BubbleList } from './BubbleList'

type Props = {
  document: TranslatePageDoc | null
  busyBubbleId: string | null
  selectedId: string | null
  onSelectBubble: (id: string) => void
  onReOCR: (bubbleId: string) => void
  onChangeBubble: (id: string, patch: Partial<TranslateBubble>) => void
  onMoveBubble: (id: string, delta: number) => void
  onAddBubble: () => void
  onDeleteBubble: () => void
}

export function TranslateInspector({
  document,
  busyBubbleId,
  selectedId,
  onSelectBubble,
  onReOCR,
  onChangeBubble,
  onMoveBubble,
  onAddBubble,
  onDeleteBubble,
}: Props) {
  const selected = document?.bubbles.find((bubble) => bubble.id === selectedId) ?? null

  return (
    <aside className="flex h-full w-[330px] shrink-0 flex-col border-l border-ink-800 bg-ink-900">
      <div className="scroll-thin flex-1 overflow-y-auto">
        {document ? (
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
