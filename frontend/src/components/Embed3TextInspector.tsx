import { Loader2, Trash2 } from 'lucide-react'
import type { Embed3Font, Embed3TextLayer } from '../api'
import { Embed3NumberInput } from './Embed3NumberInput'
import { Embed3StyleFields, Labeled, fieldClass, labelClass, type TextStyleValues } from './Embed3StyleFields'

type Props = {
  layer: Embed3TextLayer
  fonts: Embed3Font[]
  busy: boolean
  rendering: boolean
  onChange: (patch: Partial<Embed3TextLayer>) => void
  onDelete: () => void
}

export function Embed3TextInspector({
  layer,
  fonts,
  busy,
  rendering,
  onChange,
  onDelete,
}: Props) {
  const dirty = layer.needRender || !layer.renderedKey

  return (
    <div className="flex flex-col gap-2 border-t border-ink-800 px-4 py-3">
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-semibold text-ink-0">Text layer</span>
        <div className="flex items-center gap-1.5">
          <span
            className={`flex items-center gap-1 rounded px-1.5 py-0.5 text-[9px] ${
              rendering
                ? 'bg-accent-500/15 text-accent-300'
                : dirty
                  ? 'bg-amber-500/15 text-amber-300 light:text-amber-700'
                  : 'bg-emerald-500/15 text-emerald-300 light:text-emerald-700'
            }`}
            title={
              rendering
                ? 'Rasterising this text'
                : dirty
                  ? 'The cached bitmap does not match these settings'
                  : 'Cached bitmap is current'
            }
          >
            {rendering && <Loader2 size={9} className="animate-spin" />}
            {rendering ? 'rendering…' : dirty ? 'needs render' : `rendered ${layer.w}×${layer.h}`}
          </span>
          <button
            type="button"
            onClick={onDelete}
            disabled={busy}
            title="Delete this text layer"
            className="grid h-6 w-6 place-items-center rounded border border-ink-700 text-ink-400 transition hover:border-red-500 hover:text-red-300 disabled:opacity-40"
          >
            <Trash2 size={11} />
          </button>
        </div>
      </div>

      <label className="block">
        <span className={labelClass}>Text · newline starts a column</span>
        <textarea
          value={layer.text}
          rows={3}
          disabled={busy}
          spellCheck={false}
          onChange={(event) => onChange({ text: event.target.value })}
          className={`${fieldClass} mt-1 resize-y font-mono leading-relaxed`}
        />
      </label>

      <div className="grid grid-cols-2 gap-1.5">
        <Labeled label="centre X">
          <Embed3NumberInput
            value={layer.anchorX}
            integer
            disabled={busy}
            onChange={(next) => onChange({ anchorX: next })}
            className={fieldClass}
          />
        </Labeled>
        <Labeled label="top Y">
          <Embed3NumberInput
            value={layer.y}
            integer
            disabled={busy}
            onChange={(next) => onChange({ y: next })}
            className={fieldClass}
          />
        </Labeled>
      </div>

      <Embed3StyleFields
        value={layer as TextStyleValues}
        fonts={fonts}
        busy={busy}
        onChange={onChange}
      />

      <label className="flex items-center gap-2">
        <span className="w-12 text-[9px] uppercase tracking-wide text-ink-500">opacity</span>
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={layer.opacity}
          disabled={busy}
          onChange={(event) => onChange({ opacity: Number(event.target.value) })}
          className="min-w-0 flex-1 accent-accent-500"
        />
        <span className="w-10 text-right text-[9px] text-ink-500">{Math.round(layer.opacity * 100)}%</span>
      </label>
    </div>
  )
}
