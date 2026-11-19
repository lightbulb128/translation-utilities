import { Loader2 } from 'lucide-react'
import type {
  Embed3Font,
  Embed3PageDoc,
  Embed3SelectionPreview,
  Embed3TextLayer,
  InpaintModelId,
  InpaintModelOption,
} from '../api'
import type { Embed3Tool } from './Embed3Canvas'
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
  tool: Embed3Tool
  brushRadius: number
  tolerance: number
  grow: number
  fillColor: string
  useSample: boolean
  fillMode: 'color' | InpaintModelId
  fillSeed: number
  fillPrompt: string
  fillUpsamplePrompt: boolean
  fillFlatFill: boolean
  fillBusy: boolean
  models: InpaintModelOption[]
  busy: boolean
  textBusy: boolean
  renderingId: string | null
  onTolerance: (value: number) => void
  onGrow: (value: number) => void
  onBrushRadius: (value: number) => void
  onFillColor: (value: string) => void
  onUseSample: (value: boolean) => void
  onFillMode: (value: 'color' | InpaintModelId) => void
  onFillSeed: (value: number) => void
  onFillPrompt: (value: string) => void
  onFillUpsamplePrompt: (value: boolean) => void
  onFillFlatFill: (value: boolean) => void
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
  const model = props.models.find((item) => item.id === props.fillMode) ?? null
  const fillIsModel = props.fillMode !== 'color'

  return (
    <aside className="scroll-thin flex h-full w-[352px] shrink-0 flex-col overflow-y-auto border-l border-ink-800 bg-ink-900">
      {props.tool === 'erase' && (
        <section className="border-b border-ink-800 px-4 py-3">
          <div className="flex items-center justify-between">
            <span className={labelClass}>Erase brush</span>
            <span className="font-mono text-[9px] text-ink-500">{props.brushRadius} px</span>
          </div>
          <label className="mt-2 flex items-center gap-2">
            <span className="w-16 text-[10px] text-ink-400">Radius</span>
            <input
              type="range"
              min={2}
              max={200}
              step={1}
              value={props.brushRadius}
              onChange={(event) => props.onBrushRadius(Number(event.target.value))}
              className="min-w-0 flex-1 accent-accent-500"
            />
            <Embed3NumberInput
              value={props.brushRadius}
              min={1}
              max={400}
              integer
              ariaLabel="erase radius"
              onChange={props.onBrushRadius}
              className={`${fieldBase} w-14`}
            />
          </label>
          <p className="mt-1.5 text-[9px] leading-relaxed text-ink-600">
            Tinted areas are painted raster edits. Drag over them to bring the source scan
            back; strokes are normal raster history entries, so hide, delete or undo them.
          </p>
        </section>
      )}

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

        <label className="mt-2 flex items-center gap-2">
          <span className="w-16 text-[10px] text-ink-400">Fill with</span>
          <select
            value={props.fillMode}
            onChange={(event) => props.onFillMode(event.target.value as 'color' | InpaintModelId)}
            className={`${fieldBase} min-w-0 flex-1`}
          >
            <option value="color">Colour</option>
            {props.models.map((option) => (
              <option key={option.id} value={option.id} disabled={!option.available}>
                {option.label}{option.available ? '' : ' (unavailable)'}
              </option>
            ))}
          </select>
        </label>

        {fillIsModel ? (
          <>
            {model?.generative && (
              <label className="mt-2 block text-[10px] text-ink-400">
                {props.fillMode === 'flux3' ? 'Finished scene (empty uses default)' : 'Prompt (empty uses default)'}
                <textarea
                  aria-label="Model fill prompt"
                  rows={3}
                  maxLength={4000}
                  value={props.fillPrompt}
                  onChange={(event) => props.onFillPrompt(event.target.value)}
                  className={`${fieldBase} mt-1 w-full`}
                />
              </label>
            )}
            {props.fillMode === 'flux3' && (
              <label className="mt-2 flex items-center gap-2 text-[10px] text-ink-400">
                <input type="checkbox" checked={props.fillUpsamplePrompt}
                  onChange={(event) => props.onFillUpsamplePrompt(event.target.checked)} />
                Expand scene prompt locally (slower; extra model download)
              </label>
            )}
            <label className="mt-2 flex items-center gap-2 text-[10px] text-ink-400">
              <input type="checkbox" checked={props.fillFlatFill}
                onChange={(event) => props.onFillFlatFill(event.target.checked)} />
              Fast solid fill for uniform areas
            </label>
            {model?.generative && (
              <label className="mt-1 flex items-center gap-2">
                <span className="w-16 text-[10px] text-ink-400">Seed</span>
                <Embed3NumberInput
                  value={props.fillSeed}
                  min={0}
                  max={2147483647}
                  integer
                  ariaLabel="model seed"
                  onChange={props.onFillSeed}
                  className={`${fieldBase} w-28`}
                />
              </label>
            )}
            <p className="mt-1.5 text-[9px] leading-relaxed text-ink-600">
              {model?.detail
                ? model.detail
                : 'Runs the local model on the selection and stores the result as a raster patch; replay and export never infer again.'}
            </p>
          </>
        ) : (
          <div className="mt-1 flex items-center gap-1.5">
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
          </div>
        )}

        <div className="mt-2 flex items-center gap-1.5">
          <button
            type="button"
            onClick={props.onFill}
            disabled={props.busy || props.fillBusy || !doc.selection.length}
            title={fillIsModel
              ? 'Fill the current selection with the local inpainting model'
              : 'Paint the current selection on the raster layer'}
            className="ml-auto flex items-center gap-1 rounded-md bg-accent-500 px-3 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
          >
            {props.selectionBusy || props.fillBusy ? <Loader2 size={11} className="animate-spin" /> : null}
            {fillIsModel ? 'Inpaint' : 'Fill'}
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
