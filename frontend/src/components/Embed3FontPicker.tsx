import { useMemo } from 'react'
import { api, type Embed3Font } from '../api'

type Props = {
  fonts: Embed3Font[]
  selectedId: string
  busy?: boolean
  onSelect: (font: Embed3Font) => void
}

/** A fixed horizontal sample keeps every font comparable at a glance. */
const SAMPLE_TEXT = '样例文字'

/** Font dropdown plus a cached sample rendered by the server. */
export function Embed3FontPicker({ fonts, selectedId, busy, onSelect }: Props) {
  const selected = useMemo(
    () => fonts.find((font) => font.id === selectedId) ?? null,
    [fonts, selectedId],
  )
  const supportsLigatures = Boolean(selected?.features.some((tag) => tag === 'liga' || tag === 'dlig'))

  if (!fonts.length) {
    return (
      <p className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[10px] text-amber-300 light:text-amber-700">
        No fonts found. Put <code className="font-mono">.ttf</code> / <code className="font-mono">.otf</code>{' '}
        files in the repository&apos;s <code className="font-mono">.fonts/</code> folder.
      </p>
    )
  }

  return (
    <div className="flex flex-col gap-1.5">
      <select
        value={selectedId}
        disabled={busy}
        onChange={(event) => {
          const font = fonts.find((item) => item.id === event.target.value)
          if (font) onSelect(font)
        }}
        className="w-full rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-100 outline-none focus:border-accent-500 disabled:opacity-60"
      >
        {selectedId && !selected && <option value={selectedId}>(unavailable font)</option>}
        {fonts.map((font) => (
          <option key={font.id} value={font.id}>
            {font.name}
            {font.subfamily && font.subfamily !== 'Regular' ? ` · ${font.subfamily}` : ''}
          </option>
        ))}
      </select>

      {selected ? (
        <>
          <div className="flex h-[92px] items-center justify-center overflow-hidden rounded-md border border-ink-800 bg-white px-2">
            <img
              src={api.embed3FontSampleUrl(selected.id, SAMPLE_TEXT, 42, false)}
              alt={`${selected.name} sample`}
              className="max-h-[84px] max-w-full object-contain"
            />
          </div>
          <div className="flex flex-wrap items-center gap-1 px-0.5">
            <span className="text-[9px] text-ink-600">
              {selected.family || selected.name} · {selected.outlines.toUpperCase()} ·{' '}
              {selected.sizeMb.toFixed(1)} MB
            </span>
            {supportsLigatures && (
              <span className="rounded bg-accent-500/15 px-1 py-0.5 text-[9px] text-accent-300">liga</span>
            )}
          </div>
        </>
      ) : (
        <p className="px-0.5 text-[10px] text-ink-500">Pick a font to see a sample.</p>
      )}
    </div>
  )
}
