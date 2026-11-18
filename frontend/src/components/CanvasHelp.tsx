import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { HelpCircle, X } from 'lucide-react'

export type CanvasHelpPage = 'align' | 'translate' | 'embed3'

type HelpEntry = { input: string; action: string }
type HelpSection = { title: string; entries: HelpEntry[] }
type HelpContent = { page: string; sections: HelpSection[] }

const HELP: Record<CanvasHelpPage, HelpContent> = {
  align: {
    page: 'Align & Crop',
    sections: [
      {
        title: 'Mouse',
        entries: [
          { input: 'Wheel', action: 'Zoom at the pointer.' },
          { input: 'Space-drag', action: 'Pan the view.' },
          { input: 'Mid-drag', action: 'Pan from anywhere, including over the crop handles.' },
          { input: 'Drag', action: 'Move the crop box when the press starts inside it.' },
          { input: 'Drag handle', action: 'Resize the crop box; the thirds grid stays as a guide.' },
          { input: 'Shift-drag', action: 'Draw a reference line on empty canvas and read its tilt.' },
        ],
      },
      {
        title: 'Keyboard',
        entries: [
          { input: 'Shift', action: 'Hold for the reference-line crosshair.' },
          { input: '[ / ]', action: 'Rotate the correction by 0.01° (Shift: 0.001°).' },
          { input: 'Arrows', action: 'Move the crop box 1 px (Shift: 10 px).' },
          { input: 'Q / E', action: 'Previous / next page.' },
          { input: 'G', action: 'Detect the alignment of this page.' },
          { input: 'Ctrl+E', action: 'Export every page.' },
          { input: 'Esc', action: 'Discard the reference line.' },
        ],
      },
    ],
  },
  translate: {
    page: 'Translate',
    sections: [
      {
        title: 'Mouse',
        entries: [
          { input: 'Wheel', action: 'Zoom at the pointer.' },
          { input: 'Wheel', action: 'Scroll the page filmstrip while hovering it.' },
          { input: 'Space-drag', action: 'Pan the view.' },
          { input: 'Mid-drag', action: 'Pan from anywhere.' },
          { input: 'Drag empty', action: 'Draw a new text box.' },
          { input: 'Drag box', action: 'Move the box; drag a handle to resize it.' },
          { input: 'Hover box', action: 'Preview its original and translated text.' },
        ],
      },
      {
        title: 'Keyboard',
        entries: [
          { input: 'Q / E', action: 'Previous / next page.' },
          { input: 'Z', action: 'Toggle the selected box between inside and outside bubble.' },
          { input: 'Delete', action: 'Delete the selected box.' },
          { input: 'Ctrl+Enter', action: 'Refine translation: next translation.' },
          { input: 'Ctrl+ ↑ / ↓', action: 'Refine translation: previous / next translation.' },
          { input: 'Ctrl+ ← / →', action: 'Refine translation: previous / next page.' },
          { input: 'Shift+Delete', action: 'Refine translation: delete the focused region.' },
        ],
      },
    ],
  },
  embed3: {
    page: 'Embed v3',
    sections: [
      {
        title: 'Mouse',
        entries: [
          { input: 'Wheel', action: 'Zoom at the pointer.' },
          { input: 'Wheel', action: 'Scroll the page filmstrip while hovering it.' },
          { input: 'Space-drag', action: 'Pan the view.' },
          { input: 'Mid-drag', action: 'Pan from anywhere.' },
          { input: 'Click text', action: 'Select a text layer; drag it to move it.' },
          { input: 'Click paper', action: 'Bubble tool: select the bubble under the pointer.' },
          { input: 'Alt-click', action: 'Subtract from the selection instead of adding.' },
          { input: 'Drag', action: 'Rectangle tool: draw a selection rectangle.' },
          { input: 'Click', action: 'Text tool: place a new text layer.' },
          { input: 'Drag', action: 'Erase tool: brush painted edits back to the source.' },
        ],
      },
      {
        title: 'Keyboard',
        entries: [
          { input: 'A', action: 'Select / move tool.' },
          { input: 'W', action: 'Bubble selection tool.' },
          { input: 'M', action: 'Rectangle selection tool.' },
          { input: 'T', action: 'Text tool.' },
          { input: 'E', action: 'Erase tool.' },
          { input: '1 – 5', action: 'Tool aliases in the same order.' },
          { input: 'D', action: 'Deselect the text layer first, then the mask selection.' },
          { input: 'L', action: 'Cycle raster opacity 100 → 70 → 0 %.' },
          { input: '0', action: 'Zoom to 100 % of the document pixels.' },
          { input: 'Z', action: 'Toggle vertical / horizontal for the selected text.' },
          { input: '+ / -', action: 'Step the font size by 6 px.' },
          { input: 'Arrows', action: 'Nudge the selected text 1 px (Shift: 10 px).' },
          { input: 'Delete', action: 'Delete the selected text layer.' },
          { input: 'Esc', action: 'Clear the text selection.' },
          { input: 'Ctrl+Z', action: 'Undo; Ctrl+Shift+Z or Ctrl+Y redoes.' },
        ],
      },
    ],
  },
}

type Props = {
  page: CanvasHelpPage
  className?: string
}

/** Canvas corner button that opens the mouse/keyboard reference for its page. */
export function CanvasHelp({ page, className }: Props) {
  const [open, setOpen] = useState(false)
  const close = useCallback(() => setOpen(false), [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== '?' || event.ctrlKey || event.metaKey || event.altKey) return
      const target = event.target as HTMLElement | null
      if (target && (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable)) return
      event.preventDefault()
      setOpen((current) => !current)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Mouse and keyboard help"
        aria-haspopup="dialog"
        title="Mouse and keyboard help (?)"
        className={
          className ??
          'pointer-events-auto grid h-7 w-7 place-items-center rounded border border-ink-700 bg-ink-900/85 text-ink-300 transition hover:border-ink-500 hover:text-ink-0'
        }
      >
        <HelpCircle size={14} />
      </button>
      {open ? <CanvasHelpDialog content={HELP[page]} onClose={close} /> : null}
    </>
  )
}

function CanvasHelpDialog({ content, onClose }: { content: HelpContent; onClose: () => void }) {
  const panel = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const previous = document.activeElement
    const node = panel.current
    node?.focus()
    // A native listener keeps every key inside the dialog: the page binds its own
    // tool hotkeys on window and would otherwise react behind the overlay.
    const onKeyDown = (event: KeyboardEvent) => {
      event.stopPropagation()
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
    }
    node?.addEventListener('keydown', onKeyDown)
    return () => {
      node?.removeEventListener('keydown', onKeyDown)
      if (previous instanceof HTMLElement) previous.focus()
    }
  }, [onClose])

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby="canvas-help-title"
        tabIndex={-1}
        className="flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded-lg border border-ink-700 bg-ink-900 shadow-2xl outline-none"
      >
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-ink-700 px-4 py-3">
          <div>
            <h2 id="canvas-help-title" className="flex items-center gap-2 text-sm font-semibold text-ink-0">
              <HelpCircle size={15} className="text-ink-400" />
              Mouse &amp; keyboard help
            </h2>
            <p className="mt-1 text-[11px] leading-snug text-ink-400">{content.page} page</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close help"
            title="Close (Esc)"
            className="rounded p-1 text-ink-400 transition hover:bg-ink-800 hover:text-ink-0"
          >
            <X size={15} />
          </button>
        </header>

        <div className="scroll-thin grid min-h-0 flex-1 gap-4 overflow-y-auto p-4 sm:grid-cols-2">
          {content.sections.map((section) => (
            <section key={section.title} aria-label={section.title}>
              <h3 className="mb-2 text-[10px] font-semibold uppercase tracking-wide text-ink-400">
                {section.title}
              </h3>
              <dl className="space-y-1.5">
                {section.entries.map((entry, index) => (
                  <div
                    key={`${entry.input}-${index}`}
                    className="grid grid-cols-[6.5rem_1fr] items-start gap-3"
                  >
                    <dt className="justify-self-start rounded border border-ink-700 bg-ink-850 px-1.5 py-0.5 font-mono text-[10px] leading-snug text-ink-200">
                      {entry.input}
                    </dt>
                    <dd className="text-[11px] leading-snug text-ink-300">{entry.action}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>

        <footer className="shrink-0 border-t border-ink-700 px-4 py-2 text-[10px] text-ink-500">
          Press ? anywhere on this page to reopen · Esc closes
        </footer>
      </div>
    </div>,
    document.body,
  )
}
