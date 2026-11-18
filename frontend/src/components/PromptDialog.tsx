import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

type Props = {
  title: string
  description: string
  value: string
  defaultValue: string
  onSave: (value: string) => void
  onClose: () => void
}

/** Editable instruction text for one AI phase, with a restore-to-default action. */
export function PromptDialog({ title, description, value, defaultValue, onSave, onClose }: Props) {
  const [draft, setDraft] = useState(value)
  const area = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const previous = document.activeElement
    area.current?.focus()
    area.current?.setSelectionRange(0, 0)
    return () => {
      if (previous instanceof HTMLElement) previous.focus()
    }
  }, [])

  const trimmed = draft.trim()
  const save = () => {
    if (!trimmed) return
    onSave(trimmed)
    onClose()
  }

  const restore = () => {
    setDraft(defaultValue)
    area.current?.focus()
  }

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="prompt-dialog-title"
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.preventDefault()
            onClose()
          } else if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
            event.preventDefault()
            save()
          }
        }}
        className="flex max-h-full w-full max-w-2xl flex-col overflow-hidden rounded-lg border border-ink-700 bg-ink-900 shadow-2xl outline-none"
      >
        <header className="shrink-0 border-b border-ink-700 px-4 py-3">
          <h2 id="prompt-dialog-title" className="text-sm font-semibold text-ink-0">
            {title}
          </h2>
          <p className="mt-1 text-[11px] leading-snug text-ink-400">{description}</p>
        </header>
        <div className="flex min-h-0 flex-1 flex-col px-4 py-3">
          <textarea
            ref={area}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={12}
            spellCheck={false}
            className="scroll-thin min-h-64 w-full resize-y rounded border border-ink-700 bg-ink-850 px-3 py-2 font-mono text-[11px] leading-relaxed text-ink-0 outline-none focus:border-accent-500"
          />
          <p className="mt-2 text-[10px] text-ink-500">Ctrl+Enter saves · Escape cancels</p>
        </div>
        <footer className="flex shrink-0 items-center justify-between gap-2 border-t border-ink-700 px-4 py-3">
          <button
            type="button"
            onClick={restore}
            disabled={draft === defaultValue}
            className="rounded border border-ink-700 px-3 py-1.5 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0 disabled:opacity-40"
          >
            Restore default
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-ink-700 px-3 py-1.5 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={save}
              disabled={!trimmed}
              className="rounded-md bg-accent-500 px-4 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
            >
              OK
            </button>
          </div>
        </footer>
      </div>
    </div>,
    document.body,
  )
}
