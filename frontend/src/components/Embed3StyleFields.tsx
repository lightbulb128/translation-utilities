import { Minus, Plus } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Embed3Border, Embed3Font } from '../api'
import { Embed3FontPicker } from './Embed3FontPicker'
import { Embed3NumberInput } from './Embed3NumberInput'

/** The style half of a text layer: everything that affects rasterisation. */
export type TextStyleValues = {
  fontId: string
  fontSize: number
  color: string
  vertical: boolean
  rotation: number
  features: string[]
  lineHeight: number
  letterSpacing: number
  borders: Embed3Border[]
}

type Props = {
  value: TextStyleValues
  fonts: Embed3Font[]
  busy: boolean
  onChange: (patch: Partial<TextStyleValues>) => void
}

export const fieldBase =
  'rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-0 outline-none focus:border-accent-500 disabled:opacity-50'
export const fieldClass = `${fieldBase} w-full`
export const labelClass = 'text-[9px] uppercase tracking-wide text-ink-500'

export function Embed3StyleFields({ value, fonts, busy, onChange }: Props) {
  const font = fonts.find((item) => item.id === value.fontId) ?? null
  const ligatureTags = font?.features.filter((tag) => tag === 'liga' || tag === 'dlig') ?? []
  const ligaturesOn = value.features.some((tag) => tag === 'liga' || tag === 'dlig')

  const toggleLigatures = () => {
    if (ligaturesOn) {
      onChange({ features: value.features.filter((tag) => tag !== 'liga' && tag !== 'dlig') })
    } else {
      onChange({ features: [...new Set([...value.features, ...ligatureTags])] })
    }
  }

  const setBorder = (index: number, patch: Partial<Embed3Border>) => {
    onChange({
      borders: value.borders.map((border, position) =>
        position === index ? { ...border, ...patch } : border,
      ),
    })
  }

  return (
    <div className="flex flex-col gap-2">
      <Labeled label="Font">
        <Embed3FontPicker
          fonts={fonts}
          selectedId={value.fontId}
          busy={busy}
          onSelect={(next) => {
            const supported = new Set(next.features)
            onChange({
              fontId: next.id,
              features: value.features.filter((tag) => supported.has(tag)),
            })
          }}
        />
      </Labeled>

      <div className="grid grid-cols-3 gap-1.5">
        <Labeled label="size px">
          <Embed3NumberInput
            value={value.fontSize}
            min={4}
            max={1200}
            integer
            disabled={busy}
            onChange={(next) => onChange({ fontSize: next })}
            className={fieldClass}
          />
        </Labeled>
        <Labeled label="line height">
          <Embed3NumberInput
            value={value.lineHeight}
            min={0.2}
            max={2.5}
            disabled={busy}
            onChange={(next) => onChange({ lineHeight: next })}
            className={fieldClass}
          />
        </Labeled>
        <Labeled label="spacing">
          <Embed3NumberInput
            value={value.letterSpacing}
            min={-20}
            max={80}
            integer
            disabled={busy}
            onChange={(next) => onChange({ letterSpacing: next })}
            className={fieldClass}
          />
        </Labeled>
      </div>

      <div className="flex items-center gap-2">
        <span className={labelClass}>colour</span>
        <input
          type="color"
          value={value.color}
          disabled={busy}
          onChange={(event) => onChange({ color: event.target.value })}
          className="h-5 w-8 cursor-pointer rounded border border-ink-700 bg-transparent p-0"
        />
        <div className="ml-auto flex rounded-md border border-ink-700 p-0.5">
          {(['vertical', 'horizontal'] as const).map((mode) => {
            const active = value.vertical === (mode === 'vertical')
            return (
              <button
                key={mode}
                type="button"
                disabled={busy}
                onClick={() => onChange({ vertical: mode === 'vertical' })}
                className={`rounded px-1.5 py-0.5 text-[10px] transition ${
                  active ? 'bg-accent-500/20 text-accent-300' : 'text-ink-400 hover:text-ink-100'
                } disabled:opacity-40`}
              >
                {mode}
              </button>
            )
          })}
        </div>
      </div>

      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={ligaturesOn}
          disabled={busy || !ligatureTags.length}
          onChange={toggleLigatures}
        />
        <span className={`text-[10px] ${ligatureTags.length ? 'text-ink-300' : 'text-ink-600'}`}>
          ligatures ({ligatureTags.join(' + ') || 'not supported by this font'})
        </span>
      </label>

      <Labeled label={`rotation ${Math.round(value.rotation)}°`}>
        <div className="flex items-center gap-2">
          <input
            type="range"
            min={-180}
            max={180}
            step={1}
            value={value.rotation}
            disabled={busy}
            onChange={(event) => onChange({ rotation: Number(event.target.value) || 0 })}
            className="min-w-0 flex-1 accent-accent-500"
          />
          <Embed3NumberInput
            value={value.rotation}
            min={-180}
            max={180}
            integer
            disabled={busy}
            ariaLabel="rotation in degrees"
            onChange={(next) => onChange({ rotation: next })}
            className={`${fieldBase} w-14`}
          />
        </div>
      </Labeled>

      <div>
        <div className="flex items-center justify-between">
          <span className={labelClass}>border rings · fixed px</span>
          <button
            type="button"
            disabled={busy}
            onClick={() => onChange({ borders: [...value.borders, { color: '#ffffff', width: 6 }] })}
            className="flex items-center gap-0.5 rounded border border-ink-700 px-1 py-0.5 text-[9px] text-ink-300 hover:border-ink-500 hover:text-ink-0 disabled:opacity-40"
          >
            <Plus size={9} /> ring
          </button>
        </div>
        {value.borders.length === 0 ? (
          <p className="mt-1 text-[10px] text-ink-600">No outline. Rings are painted outermost first.</p>
        ) : (
          <ul className="mt-1 flex flex-col gap-1">
            {value.borders.map((border, index) => (
              <li key={index} className="flex items-center gap-1.5">
                <span className="w-10 text-[9px] text-ink-500">#{index + 1}</span>
                <input
                  type="color"
                  value={border.color}
                  disabled={busy}
                  onChange={(event) => setBorder(index, { color: event.target.value })}
                  className="h-5 w-8 cursor-pointer rounded border border-ink-700 bg-transparent p-0"
                />
                <Embed3NumberInput
                  value={border.width}
                  min={0}
                  max={200}
                  disabled={busy}
                  ariaLabel={`ring ${index + 1} width in pixels`}
                  onChange={(next) => setBorder(index, { width: next })}
                  className={`${fieldBase} w-16`}
                />
                <span className="text-[9px] text-ink-600">px</span>
                <button
                  type="button"
                  disabled={busy}
                  title="Remove this ring"
                  onClick={() =>
                    onChange({ borders: value.borders.filter((_item, position) => position !== index) })
                  }
                  className="ml-auto grid h-5 w-5 place-items-center rounded border border-ink-700 text-ink-500 hover:border-red-500 hover:text-red-300 disabled:opacity-40"
                >
                  <Minus size={10} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

export function Labeled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-0.5">
      <span className={labelClass}>{label}</span>
      {children}
    </label>
  )
}
