import { Loader2, RefreshCw } from 'lucide-react'
import type { TranslateBubble } from '../api'

type Props = {
  bubble: TranslateBubble | null
  busy?: boolean
  onChange: (patch: Partial<TranslateBubble>) => void
  onReOCR?: () => void
}

const fieldClass =
  'w-full rounded-md border border-ink-700 bg-ink-850 px-2.5 py-2 text-[11px] text-white outline-none placeholder:text-ink-600 focus:border-accent-500'

export function BubbleEditor({ bubble, busy = false, onChange, onReOCR }: Props) {
  if (!bubble) {
    return (
      <section className="px-4 py-4 text-[11px] leading-relaxed text-ink-500">
        Select a region to edit its speaker, original text and translated text.
      </section>
    )
  }

  return (
    <section className="space-y-3 px-4 py-3">
      <div className="flex items-center justify-between">
        <h3 className="text-[11px] font-semibold uppercase tracking-wide text-ink-300">
          Region {bubble.order + 1}
        </h3>
        <span className="font-mono text-[9px] text-ink-600">
          {bubble.box.w} × {bubble.box.h}
        </span>
      </div>
      {onReOCR ? (
        <button
          type="button"
          onClick={onReOCR}
          disabled={busy}
          className="flex w-full items-center justify-center gap-1.5 rounded border border-ink-700 px-2 py-1.5 text-[10px] text-ink-300 hover:border-accent-500 hover:text-white disabled:opacity-40"
        >
          {busy ? <Loader2 size={11} className="animate-spin" /> : <RefreshCw size={11} />}
          Re-read original text
        </button>
      ) : null}
      <label className="block space-y-1">
        <span className="text-[10px] text-ink-400">Type</span>
        <select
          value={bubble.kind}
          onChange={(event) => onChange({ kind: event.target.value as TranslateBubble['kind'] })}
          className={fieldClass}
        >
          <option value="inside_bubble">Inside Bubble</option>
          <option value="outside_bubble">Outside Bubble</option>
        </select>
      </label>
      <label className="block space-y-1">
        <span className="text-[10px] text-ink-400">Speaker</span>
        <input
          value={bubble.speaker}
          onChange={(event) => onChange({ speaker: event.target.value })}
          placeholder="Character, narrator, SFX, sign, etc."
          className={fieldClass}
        />
      </label>
      <label className="block space-y-1">
        <span className="text-[10px] text-ink-400">Original text</span>
        <textarea
          value={bubble.text}
          onChange={(event) => onChange({ text: event.target.value })}
          rows={3}
          placeholder="Transcribe the source text"
          className={`${fieldClass} resize-y`}
        />
      </label>
      <label className="block space-y-1">
        <span className="text-[10px] text-ink-400">Translated text</span>
        <textarea
          value={bubble.translation}
          onChange={(event) => onChange({ translation: event.target.value })}
          rows={3}
          placeholder="Write the translation"
          className={`${fieldClass} resize-y`}
        />
      </label>
      <label className="flex items-center gap-2 text-[10px] text-ink-400">
        <input
          type="checkbox"
          checked={bubble.translationLocked}
          onChange={(event) => onChange({ translationLocked: event.target.checked })}
          className="accent-accent-500"
        />
        Lock translation from AI updates
      </label>
    </section>
  )
}
