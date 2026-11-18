import { Check, Search, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, type Embed3Font } from '../api'

type Props = {
  fonts: Embed3Font[]
  selectedId: string
  onPick: (font: Embed3Font) => void
  onClose: () => void
}

/** Same fixed horizontal sample as the picker, so every card is comparable. */
const SAMPLE_TEXT = '样例文字'
const SAMPLE_SIZE = 30
const UNCATEGORIZED = 'Uncategorized'

type Group = { category: string; label: string; fonts: Embed3Font[] }

function groupFonts(fonts: Embed3Font[]): Group[] {
  const groups = new Map<string, Group>()
  for (const font of fonts) {
    const category = font.category
    const existing = groups.get(category)
    if (existing) existing.fonts.push(font)
    else groups.set(category, { category, label: category || UNCATEGORIZED, fonts: [font] })
  }
  return [...groups.values()].sort((left, right) => {
    if (!left.category) return 1
    if (!right.category) return -1
    return left.label.localeCompare(right.label, undefined, { sensitivity: 'base' })
  })
}

/** Full-screen font chooser: every face is previewed, grouped by .fonts subfolder. */
export function Embed3FontDialog({ fonts, selectedId, onPick, onClose }: Props) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<string | null>(null)
  const [failed, setFailed] = useState<Record<string, true>>({})
  const panel = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)

  const groups = useMemo(() => groupFonts(fonts), [fonts])
  const needle = query.trim().toLowerCase()
  const visible = useMemo(
    () =>
      groups
        .filter((group) => category === null || group.category === category)
        .map((group) => ({
          ...group,
          fonts: needle
            ? group.fonts.filter((font) =>
                [font.name, font.family, font.subfamily, font.postscript, font.category].some((value) =>
                  String(value ?? '').toLowerCase().includes(needle),
                ),
              )
            : group.fonts,
        }))
        .filter((group) => group.fonts.length > 0),
    [groups, category, needle],
  )
  const shown = visible.reduce((total, group) => total + group.fonts.length, 0)
  const first = visible[0]?.fonts[0] ?? null

  useEffect(() => {
    const previous = document.activeElement
    search.current?.focus()
    return () => {
      if (previous instanceof HTMLElement) previous.focus()
    }
  }, [])

  // The editor listens for tool hotkeys (A/W/M/T/E/L/D/0-5, arrows, Delete) on
  // window, so a focused card must not let them through. Escape, Enter and Tab
  // stay unmodified: this dialog's own React handlers need Escape and Enter.
  useEffect(() => {
    const node = panel.current
    if (!node) return
    const guard = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' && event.key !== 'Enter' && event.key !== 'Tab') {
        event.stopPropagation()
      }
    }
    node.addEventListener('keydown', guard)
    return () => node.removeEventListener('keydown', guard)
  }, [])

  const pick = (font: Embed3Font) => {
    onPick(font)
    onClose()
  }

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
        aria-labelledby="font-dialog-title"
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.preventDefault()
            onClose()
          } else if (event.key === 'Enter' && event.target === search.current && first) {
            event.preventDefault()
            pick(first)
          }
        }}
        className="flex max-h-full w-full max-w-5xl flex-col overflow-hidden rounded-lg border border-ink-700 bg-ink-900 shadow-2xl outline-none"
      >
        <header className="shrink-0 border-b border-ink-700 px-4 py-3">
          <div className="flex items-center gap-2">
            <h2 id="font-dialog-title" className="text-sm font-semibold text-ink-0">
              Choose a font
            </h2>
            <span className="text-[10px] text-ink-500">
              {shown} of {fonts.length}
            </span>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close font picker"
              className="ml-auto grid h-6 w-6 place-items-center rounded border border-ink-700 text-ink-400 hover:border-ink-500 hover:text-ink-0"
            >
              <X size={12} />
            </button>
          </div>

          <div className="mt-2 flex items-center gap-1.5 rounded-md border border-ink-700 bg-ink-850 px-2 focus-within:border-accent-500">
            <Search size={12} className="shrink-0 text-ink-500" />
            <input
              ref={search}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search name, family or PostScript name"
              aria-label="Search fonts"
              className="min-w-0 flex-1 bg-transparent py-1 text-[11px] text-ink-0 outline-none placeholder:text-ink-600"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                aria-label="Clear search"
                className="text-ink-500 hover:text-ink-0"
              >
                <X size={11} />
              </button>
            )}
          </div>

          <div className="mt-2 flex flex-wrap gap-1">
            <CategoryChip
              label="All"
              count={fonts.length}
              active={category === null}
              onClick={() => setCategory(null)}
            />
            {groups.map((group) => (
              <CategoryChip
                key={group.label}
                label={group.label}
                count={group.fonts.length}
                active={category === group.category}
                onClick={() => setCategory(group.category)}
              />
            ))}
          </div>
        </header>

        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {shown === 0 ? (
            <p className="py-10 text-center text-[11px] text-ink-500">
              No font matches this search.
            </p>
          ) : (
            visible.map((group) => (
              <section key={group.label} className="mb-3 last:mb-0">
                <h3 className="sticky top-0 z-10 -mx-4 bg-ink-900/95 px-4 py-1 text-[9px] uppercase tracking-wide text-ink-500 backdrop-blur">
                  {group.label}
                  <span className="ml-1 text-ink-600">({group.fonts.length})</span>
                </h3>
                <div className="mt-1.5 grid grid-cols-[repeat(auto-fill,minmax(168px,1fr))] gap-2">
                  {group.fonts.map((font) => {
                    const active = font.id === selectedId
                    return (
                      <button
                        key={font.id}
                        type="button"
                        onClick={() => pick(font)}
                        title={`${font.family || font.name}${font.subfamily ? ` · ${font.subfamily}` : ''}`}
                        className={`relative flex flex-col gap-1 rounded-md border p-1.5 text-left transition ${
                          active
                            ? 'border-accent-500 bg-accent-500/10'
                            : 'border-ink-800 bg-ink-850 hover:border-ink-500 hover:bg-ink-800'
                        }`}
                      >
                        {active && (
                          <span className="absolute right-1 top-1 z-10 grid h-4 w-4 place-items-center rounded-full bg-accent-500 text-on-accent">
                            <Check size={10} />
                          </span>
                        )}
                        <div className="flex h-[68px] items-center justify-center overflow-hidden rounded border border-ink-800 bg-white px-2">
                          {failed[font.id] ? (
                            <span className="text-[10px] text-ink-500">preview unavailable</span>
                          ) : (
                            <img
                              src={api.embed3FontSampleUrl(font.id, SAMPLE_TEXT, SAMPLE_SIZE, false)}
                              alt={`${font.name} sample`}
                              loading="lazy"
                              draggable={false}
                              onError={() => setFailed((current) => ({ ...current, [font.id]: true }))}
                              className="max-h-[60px] max-w-full object-contain"
                            />
                          )}
                        </div>
                        <span className="truncate text-[11px] text-ink-0">{font.name}</span>
                        <span className="truncate text-[9px] text-ink-500">
                          {font.subfamily && font.subfamily !== 'Regular'
                            ? font.subfamily
                            : font.family || font.outlines.toUpperCase()}
                        </span>
                      </button>
                    )
                  })}
                </div>
              </section>
            ))
          )}
        </div>

        <footer className="shrink-0 border-t border-ink-700 px-4 py-2 text-[10px] text-ink-500">
          Previews are rendered by the backend with the fixed sample “{SAMPLE_TEXT}”. Folders under{' '}
          <code className="font-mono">.fonts/</code> become categories. Click a font to apply it.
        </footer>
      </div>
    </div>,
    document.body,
  )
}

function CategoryChip({
  label,
  count,
  active,
  onClick,
}: {
  label: string
  count: number
  active: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-full border px-2 py-0.5 text-[10px] transition ${
        active
          ? 'border-accent-500 bg-accent-500/15 text-accent-300'
          : 'border-ink-700 text-ink-300 hover:border-ink-500 hover:text-ink-0'
      }`}
    >
      {label}
      <span className={active ? 'ml-1 text-accent-300/70' : 'ml-1 text-ink-600'}>{count}</span>
    </button>
  )
}
