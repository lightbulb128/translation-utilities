import { useEffect, useRef } from 'react'
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'
import type { TranslateBubble } from '../api'

type Props = {
  bubbles: TranslateBubble[]
  selectedId: string | null
  onSelect: (id: string) => void
  onMove: (id: string, delta: number) => void
  onAdd: () => void
  onDelete: () => void
}

/** Nearest ancestor that actually scrolls, i.e. the inspector's scroll container. */
function scrollParent(element: HTMLElement): HTMLElement | null {
  for (let node = element.parentElement; node; node = node.parentElement) {
    const overflowY = getComputedStyle(node).overflowY
    if ((overflowY === 'auto' || overflowY === 'scroll') && node.scrollHeight > node.clientHeight) {
      return node
    }
  }
  return null
}

export function BubbleList({ bubbles, selectedId, onSelect, onMove, onAdd, onDelete }: Props) {
  const ordered = [...bubbles].sort((a, b) => a.order - b.order)
  const selectedIndex = ordered.findIndex((bubble) => bubble.id === selectedId)
  // Without a selection the whole inspector scrolls, so the list grows to its full
  // length; only a selected region keeps the five-row window above the editor.
  const listClass =
    selectedIndex >= 0 ? 'max-h-40 space-y-1 overflow-y-auto pr-1' : 'space-y-1'
  const listRef = useRef<HTMLDivElement | null>(null)
  const rows = useRef<Record<string, HTMLDivElement | null>>({})

  useEffect(() => {
    const list = listRef.current
    const row = selectedId ? rows.current[selectedId] : null
    if (!list || !row) return
    // The canvas can select a region outside the five-row window, so scroll the
    // list to it first (never `scrollIntoView`: that also moves the panel).
    if (list.scrollHeight > list.clientHeight) {
      const rowBox = row.getBoundingClientRect()
      const listBox = list.getBoundingClientRect()
      if (rowBox.top < listBox.top) list.scrollTop += rowBox.top - listBox.top
      else if (rowBox.bottom > listBox.bottom) list.scrollTop += rowBox.bottom - listBox.bottom
    }
    // Then reveal the row in the inspector, whose sticky header covers its top edge.
    const panel = scrollParent(list)
    if (!panel) return
    const rowBox = row.getBoundingClientRect()
    const panelBox = panel.getBoundingClientRect()
    const header = panel.firstElementChild
    const top =
      header instanceof HTMLElement && getComputedStyle(header).position === 'sticky'
        ? Math.max(panelBox.top, header.getBoundingClientRect().bottom)
        : panelBox.top
    if (rowBox.top < top) panel.scrollTop -= top - rowBox.top
    else if (rowBox.bottom > panelBox.bottom) panel.scrollTop += rowBox.bottom - panelBox.bottom
  }, [selectedId])

  return (
    <section className="border-b border-ink-800 px-4 py-3">
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">
          Text regions <span className="ml-1 text-ink-600">{ordered.length}</span>
        </h3>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={onAdd}
            className="flex items-center gap-1 rounded border border-ink-700 px-2 py-1 text-[10px] text-ink-300 hover:border-accent-500 hover:text-ink-0"
          >
            <Plus size={12} /> Add
          </button>
          <button
            type="button"
            onClick={onDelete}
            disabled={selectedIndex < 0}
            aria-label="Delete selected region"
            className="grid h-6 w-6 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-red-300 light:hover:text-red-700 disabled:opacity-30"
          >
            <Trash2 size={12} />
          </button>
        </div>
      </div>

      {ordered.length ? (
        <div ref={listRef} className={listClass}>
          {ordered.map((bubble, index) => {
            const active = bubble.id === selectedId
            const preview = bubble.text || bubble.translation || 'Empty annotation'
            return (
              <div
                key={bubble.id}
                ref={(element) => {
                  rows.current[bubble.id] = element
                }}
                className={`flex items-center gap-1 rounded border px-1.5 py-1 ${
                  active ? 'border-accent-500/60 bg-accent-500/10' : 'border-transparent hover:bg-ink-850'
                }`}
              >
                <button type="button" onClick={() => onSelect(bubble.id)} className="flex min-w-0 flex-1 items-center gap-2 text-left">
                  <span className="w-5 shrink-0 text-right font-mono text-[10px] text-ink-500">{index + 1}</span>
                  <span className="truncate text-[11px] text-ink-300">{preview}</span>
                </button>
                <button
                  type="button"
                  onClick={() => onMove(bubble.id, -1)}
                  disabled={index === 0}
                  aria-label={`Move region ${index + 1} earlier`}
                  className="grid h-5 w-5 shrink-0 place-items-center rounded text-ink-500 hover:bg-ink-700 hover:text-ink-0 disabled:opacity-20"
                >
                  <ArrowUp size={11} />
                </button>
                <button
                  type="button"
                  onClick={() => onMove(bubble.id, 1)}
                  disabled={index === ordered.length - 1}
                  aria-label={`Move region ${index + 1} later`}
                  className="grid h-5 w-5 shrink-0 place-items-center rounded text-ink-500 hover:bg-ink-700 hover:text-ink-0 disabled:opacity-20"
                >
                  <ArrowDown size={11} />
                </button>
              </div>
            )
          })}
        </div>
      ) : (
        <p className="rounded border border-dashed border-ink-700 px-2 py-3 text-center text-[10px] text-ink-500">
          Drag on the page or use Add to mark a text region.
        </p>
      )}
    </section>
  )
}
