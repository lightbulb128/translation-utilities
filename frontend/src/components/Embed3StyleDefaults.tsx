import type { Embed3Font } from '../api'
import { Embed3StyleFields, type TextStyleValues } from './Embed3StyleFields'

type Props = {
  style: TextStyleValues
  fonts: Embed3Font[]
  busy: boolean
  onChange: (patch: Partial<TextStyleValues>) => void
}

/**
 * Defaults for new text; smart import inherits the font and line height.
 */
export function Embed3StyleDefaults({ style, fonts, busy, onChange }: Props) {
  return (
    <div className="flex flex-col gap-2 border-t border-ink-800 px-4 py-3">
      <div className="flex items-baseline justify-between">
        <span className="text-[11px] font-semibold text-ink-0">Text style</span>
        <span className="text-[9px] text-ink-500">Import uses font + line height</span>
      </div>
      <Embed3StyleFields value={style} fonts={fonts} busy={busy} onChange={onChange} />
    </div>
  )
}
