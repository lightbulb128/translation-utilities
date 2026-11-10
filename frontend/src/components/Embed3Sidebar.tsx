import { Loader2 } from 'lucide-react'
import type {
  Embed3Font,
  Embed3PageDoc,
  Embed3SelectionPreview,
  Embed3TextLayer,
} from '../api'
import { Embed3NumberInput } from './Embed3NumberInput'
import { Embed3StyleDefaults } from './Embed3StyleDefaults'
import type { TextStyleValues } from './Embed3StyleFields'
import { Embed3TextInspector } from './Embed3TextInspector'
import { RASTER_LAYER_ID } from './Embed3LayersPanel'

type Props = {
  doc: Embed3PageDoc
  selectedId: string | null
  fonts: Embed3Font[]
  defaultStyle: TextStyleValues
  selectionPreview: Embed3SelectionPreview | null
  selectionBusy: boolean
  tolerance: number
  grow: number
  fillColor: string
  useSample: boolean
  busy: boolean
  textBusy: boolean
  renderingId: string | null
  onTolerance: (value: number) => void
  onGrow: (value: number) => void
  onFillColor: (value: string) => void
  onUseSample: (value: boolean) => void
  onFill: () => void
  onDeselect: () => void
  onRasterOpacity: (value: number) => void
  onChangeText: (id: string, patch: Partial<Embed3TextLayer>) => void
  onChangeDefaultStyle: (patch: Partial<TextStyleValues>) => void
  onDelete: () => void
}

const labelClass = 'text-[9px] uppercase tracking-wide text-ink-500'
const fieldBase =
  'rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-0 outline-none focus:border-accent-500 disabled:opacity-50'

/** Right-hand tool panel: selection, text settings and raster layer settings. */
export function Embed3Sidebar(props: Props) {
  const { doc, selectedId, fonts } = props
  const selected = doc.texts.find((layer) => layer.id === selectedId) ?? null
  const rendering = Boolean(selected && props.renderingId === selected.id)

  return (
    <aside className="scroll-thin flex h-full w-[352px] shrink-0 flex-col overflow-y-auto border-l border-ink-800 bg-ink-900">
      <section className="border-b border-ink-800 px-4 py-3">
        <div className="flex items-center justify-between">
          <span className={labelClass}>Selection</span>
          {props.selectionBusy ? (
            <span className="flex items-center gap-1 text-[9px] text-ink-500">
              <Loader2 size={9} className="animate-spin" /> working…
            </span>
          ) : props.selectionPreview ? (
            <span className="font-mono text-[9px] text-accent-300">
              {props.selectionPreview.coverage.toFixed(2)}% ·{' '}
              {props.selectionPreview.pixels.toLocaleString()} px
            </span>
          ) : (
            <span className="text-[9px] text-ink-600">none</span>
          )}
        </div>

        <label className="mt-2 flex items-center gap-2">
          <span className="w-16 text-[10px] text-ink-400">Tolerance</span>
          <input
            type="range"
            min={0}
            max={120}
            step={1}
            value={props.tolerance}
            onChange={(event) => props.onTolerance(Number(event.target.value))}
            className="min-w-0 flex-1 accent-accent-500"
          />
          <Embed3NumberInput
            value={props.tolerance}
            min={0}
            max={255}
            integer
            ariaLabel="tolerance"
            onChange={props.onTolerance}
            className={`${fieldBase} w-14`}
          />
        </label>
        <label className="mt-1 flex items-center gap-2">
          <span className="w-16 text-[10px] text-ink-400">Grow</span>
          <input
            type="range"
            min={0}
            max={16}
            step={1}
            value={props.grow}
            onChange={(event) => props.onGrow(Number(event.target.value))}
            className="min-w-0 flex-1 accent-accent-500"
          />
          <span className="w-14 text-right text-[10px] text-ink-500">{props.grow} px</span>
        </label>

        <div className="mt-2 flex items-center gap-1.5">
          <label className="flex items-center gap-1 text-[10px] text-ink-400">
            <input
              type="checkbox"
              checked={props.useSample}
              onChange={(event) => props.onUseSample(event.target.checked)}
            />
            sample
          </label>
          <input
            type="color"
            value={props.fillColor}
            disabled={props.useSample}
            onChange={(event) => props.onFillColor(event.target.value)}
            className="h-6 w-9 cursor-pointer rounded border border-ink-700 bg-transparent p-0 disabled:opacity-40"
          />
          <button
            type="button"
            onClick={props.onFill}
            disabled={props.busy || !doc.selection.length}
            title="Paint the current selection on the raster layer"
            className="ml-auto flex items-center gap-1 rounded-md bg-accent-500 px-3 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
          >
            {props.selectionBusy ? <Loader2 size={11} className="animate-spin" /> : null}
            Fill
          </button>
          <button
            type="button"
            onClick={props.onDeselect}
            disabled={props.busy || !doc.selection.length}
            className="rounded-md border border-ink-700 px-2 py-1.5 text-[10px] text-ink-300 hover:border-ink-500 hover:text-ink-0 disabled:opacity-40"
          >
            Deselect
          </button>
        </div>
        <p className="mt-1.5 text-[9px] leading-relaxed text-ink-600">
          Bubble selects the connected paper region and its enclosed holes. Rectangle adds a box. New
          selections union; hold <kbd className="font-mono">Alt</kbd> to subtract.
        </p>
      </section>

      {selected ? (
        <Embed3TextInspector
          layer={selected}
          fonts={fonts}
          busy={props.textBusy}
          rendering={rendering}
          onChange={(patch) => props.onChangeText(selected.id, patch)}
          onDelete={props.onDelete}
        />
      ) : (
        <Embed3StyleDefaults
          style={props.defaultStyle}
          fonts={fonts}
          busy={props.textBusy}
          onChange={props.onChangeDefaultStyle}
        />
      )}

      {selectedId === RASTER_LAYER_ID && (
        <div className="flex flex-col gap-1.5 border-t border-ink-800 px-4 py-3">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-ink-0">Raster layer</span>
            <span className="font-mono text-[9px] text-ink-500">{doc.fills.length} fill(s)</span>
          </div>
          <label className="flex items-center gap-2">
            <span className="w-12 text-[9px] uppercase tracking-wide text-ink-500">opacity</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={doc.rasterOpacity}
              disabled={props.textBusy}
              onChange={(event) => props.onRasterOpacity(Number(event.target.value))}
              className="min-w-0 flex-1 accent-accent-500"
            />
            <span className="w-10 text-right font-mono text-[10px] text-ink-400">
              {Math.round(doc.rasterOpacity * 100)}%
            </span>
          </label>
          <p className="text-[9px] leading-relaxed text-ink-600">
            Fills live on this one layer above the untouched scan. Lowering the opacity fades every fill
            back toward the original pixels; the text layers keep their own opacity.
          </p>
        </div>
      )}
    </aside>
  )
}
