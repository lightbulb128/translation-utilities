import { Fragment } from 'react'
import {
  Check,
  Download,
  Eye,
  EyeOff,
  FileText,
  Languages,
  Layers,
  Lock,
  Loader2,
  Plus,
  Scan,
  Trash2,
  Type,
  X,
} from 'lucide-react'
import type { Embed3ExportStatus, Embed3PageDoc, Embed3PageInfo, Embed3SelectionSource } from '../api'

type Props = {
  page: Embed3PageInfo
  doc: Embed3PageDoc
  selectedId: string | null
  busy: boolean
  importOverwrite: boolean
  exportScope: 'page' | 'all'
  exportStatus: Embed3ExportStatus | null
  onSelect: (id: string | null) => void
  onToggleVisible: (id: string) => void
  onMoveLayer: (id: string, delta: number) => void
  onRasterOpacity: (value: number) => void
  onNewText: () => void
  onRemoveAllTexts: () => void
  onImport: () => void
  onImportOverwrite: (value: boolean) => void
  onToggleFill: (id: string) => void
  onDeleteFill: (id: string) => void
  activeSelectionId: string
  onSelectSource: (source: Embed3SelectionSource | null) => void
  onCopySelection: () => void
  onExportScope: (scope: 'page' | 'all') => void
  onExport: () => void
  onExportLabelPlus: () => void
  labelPlusBusy: boolean
}

const labelClass = 'text-[9px] uppercase tracking-wide text-ink-500'

/** Synthetic layer id for the single raster edit layer (fills). */
export const RASTER_LAYER_ID = 'raster'

/** Opacity steps the raster layer row cycles through. */
export const RASTER_OPACITY_STEPS = [1, 0.7, 0]

export function Embed3LayersPanel(props: Props) {
  const { page, doc, selectedId } = props
  const orderedTexts = [...doc.texts].reverse()
  const rasterPercent = Math.round(doc.rasterOpacity * 100)
  const cycleRasterOpacity = () => {
    const index = RASTER_OPACITY_STEPS.findIndex((step) => Math.abs(step - doc.rasterOpacity) < 0.02)
    props.onRasterOpacity(RASTER_OPACITY_STEPS[(index + 1) % RASTER_OPACITY_STEPS.length])
  }

  return (
    <aside className="flex h-full w-[268px] shrink-0 flex-col border-r border-ink-800 bg-ink-900">
      <div className="border-b border-ink-800 px-4 py-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-[12px] font-semibold text-ink-0">Embed v3</h2>
          <span className="font-mono text-[10px] text-ink-500">
            {page.width}×{page.height}
            {page.dpi ? ` · ${Math.round(page.dpi)} dpi` : ''}
          </span>
        </div>
        <div className="mt-2 flex gap-2">
          <button
            type="button"
            onClick={props.onNewText}
            disabled={props.busy}
            className="flex flex-1 items-center justify-center gap-1 rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-300 hover:border-ink-500 hover:text-ink-0 disabled:opacity-50"
          >
            <Plus size={12} /> New text
          </button>
          <button
            type="button"
            onClick={props.onImport}
            disabled={props.busy || page.translatedCount === 0}
            title={
              page.translatedCount === 0
                ? 'No translated bubbles on this page yet'
                : 'Review per-region typography, cleanup masks and clearing methods using the selected font and line height'
            }
            className="flex flex-1 items-center justify-center gap-1 rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-300 hover:border-ink-500 hover:text-ink-0 disabled:opacity-50"
          >
            <Languages size={12} /> Smart import ({page.translatedCount})
          </button>
        </div>
        <button
          type="button"
          onClick={props.onRemoveAllTexts}
          disabled={props.busy || doc.texts.length === 0}
          className="mt-2 flex w-full items-center justify-center gap-1 rounded-md border border-ink-700 px-2 py-1.5 text-[11px] text-ink-400 hover:border-red-500/60 hover:text-red-300 disabled:opacity-40 light:hover:text-red-700"
        >
          <Trash2 size={12} /> Remove all text layers
        </button>
        <label className="mt-2 flex items-start gap-1.5 text-[10px] leading-snug text-ink-500">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={props.importOverwrite}
            onChange={(event) => props.onImportOverwrite(event.target.checked)}
          />
          re-layout previously imported layers (replaces their text, position and style)
        </label>
      </div>

      <div className="flex items-center justify-between px-4 pb-1 pt-3">
        <span className={labelClass}>Layers</span>
        <span className="text-[9px] text-ink-600">
          {doc.texts.length} text · {doc.fills.length} fill
        </span>
      </div>

      <ul className="scroll-thin min-h-0 flex-1 overflow-y-auto pb-2">
        <li className="flex items-center gap-2 px-4 py-1.5 text-[11px] text-ink-500">
          <Lock size={12} />
          <span className="flex-1">Background · source</span>
          <span className="font-mono text-[9px] text-ink-600">{page.mode}</span>
        </li>
        <li className={selectedId === RASTER_LAYER_ID ? 'bg-ink-800' : ''}>
          <div className="flex items-center gap-1.5 px-4 py-1.5">
            <button
              type="button"
              onClick={() => props.onSelect(RASTER_LAYER_ID)}
              className="flex min-w-0 flex-1 items-center gap-2 text-left text-[11px] text-ink-300"
            >
              <Layers size={12} className="shrink-0 text-emerald-400 light:text-emerald-600" />
              <span className={`flex-1 truncate ${selectedId === RASTER_LAYER_ID ? 'text-ink-0' : ''}`}>
                Raster edits
              </span>
              <span className="shrink-0 font-mono text-[9px] text-ink-600">{doc.fills.length} fill</span>
            </button>
            <button
              type="button"
              onClick={cycleRasterOpacity}
              disabled={props.busy}
              title="Cycle layer opacity: 100% → 70% → 0%"
              className={`shrink-0 rounded border border-ink-700 px-1.5 py-0.5 font-mono text-[9px] transition hover:border-ink-500 hover:text-ink-0 disabled:opacity-40 ${
                rasterPercent === 0 ? 'text-ink-600' : 'text-ink-400'
              }`}
            >
              {rasterPercent}%
            </button>
          </div>
        </li>

        {[...doc.fills].reverse().map((fill) => (
          <li key={fill.id} className="flex items-center gap-2 py-1 pl-9 pr-4 text-[10px] text-ink-500">
            <span className="min-w-0 flex-1 truncate" title={fill.erase
              ? 'Erase stroke: restores the source pixels under it'
              : fill.patch
                ? `${fill.patch.model} · seed ${fill.patch.seed} · saved patch (no inference on export)`
                : undefined}>
              {fill.erase
                ? 'Erase stroke'
                : `${fill.bubbleId ? 'Auto cleanup' : 'Manual fill'} · ${fill.patch ? fill.patch.model : fill.color}`}
            </span>
            <button type="button" disabled={props.busy}
              title={fill.visible === false ? 'Show fill' : 'Hide fill'}
              aria-label={fill.visible === false ? 'Show fill' : 'Hide fill'}
              onClick={() => props.onToggleFill(fill.id)}
              className="hover:text-ink-0 disabled:opacity-40">
              {fill.visible === false ? <EyeOff size={12} /> : <Eye size={12} />}
            </button>
            <button type="button" disabled={props.busy} title="Delete fill" aria-label="Delete fill"
              onClick={() => props.onDeleteFill(fill.id)}
              className="hover:text-red-400 light:hover:text-red-600 disabled:opacity-40">
              <Trash2 size={12} />
            </button>
          </li>
        ))}

        {orderedTexts.length === 0 && (
          <li className="px-4 py-3 text-center text-[10px] leading-relaxed text-ink-500">
            No text yet. Import translations, or add text and click the page.
          </li>
        )}

        <li className={`px-4 py-2 ${props.activeSelectionId === 'user' ? 'bg-accent-500/10' : ''}`}>
          <button type="button" disabled={props.busy} onClick={() => props.onSelectSource(null)}
            className="flex items-center gap-2 text-[11px] text-ink-300 disabled:opacity-40">
            <Scan size={12} /> Selection · user
            <span className="text-[9px] text-ink-500">{doc.selection.length} op</span>
          </button>
          {props.activeSelectionId !== 'user' && props.activeSelectionId !== 'none' && (
            <button type="button" disabled={props.busy} onClick={props.onCopySelection}
              className="mt-1 text-[10px] text-accent-400 disabled:opacity-40">
              Copy active mask to user selection
            </button>
          )}
        </li>

        {orderedTexts.map((layer) => {
          const active = layer.id === selectedId
          const index = doc.texts.findIndex((item) => item.id === layer.id)
          const preview = layer.text.split('\n').find((line) => line.trim()) ?? 'Text'
          return (
            <Fragment key={layer.id}>
            <li className={`flex items-center gap-1.5 px-3 py-1.5 ${active ? 'bg-ink-800' : ''}`}>
              <button
                type="button"
                onClick={() => props.onSelect(layer.id)}
                className="flex min-w-0 flex-1 items-center gap-2 text-left"
              >
                <Type size={12} className="shrink-0 text-accent-400" />
                <span className={`truncate text-[11px] ${active ? 'text-ink-0' : 'text-ink-300'}`}>{preview}</span>
                <span
                  title={layer.accepted
                    ? 'Accepted: rasterised into exports'
                    : 'Unaccepted: exported to labelplus.txt only'}
                  className="shrink-0"
                >
                  {layer.accepted
                    ? <Check size={11} className="text-emerald-400" />
                    : <X size={11} className="text-amber-400" />}
                </span>
                <span
                  title={layer.needRender ? 'Needs render' : 'Rendered'}
                  className={`ml-auto h-1.5 w-1.5 shrink-0 rounded-full ${
                    layer.needRender || !layer.renderedKey ? 'bg-amber-400' : 'bg-emerald-400'
                  }`}
                />
              </button>
              <button
                type="button"
                title={layer.visible ? 'Hide layer' : 'Show layer'}
                onClick={() => props.onToggleVisible(layer.id)}
                className="text-ink-500 hover:text-ink-0"
              >
                {layer.visible ? <Eye size={12} /> : <EyeOff size={12} />}
              </button>
              <div className="flex flex-col">
                <button
                  type="button"
                  title="Move up"
                  disabled={index === doc.texts.length - 1}
                  onClick={() => props.onMoveLayer(layer.id, 1)}
                  className="text-[8px] leading-none text-ink-600 hover:text-ink-0 disabled:opacity-20"
                >
                  ▲
                </button>
                <button
                  type="button"
                  title="Move down"
                  disabled={index === 0}
                  onClick={() => props.onMoveLayer(layer.id, -1)}
                  className="text-[8px] leading-none text-ink-600 hover:text-ink-0 disabled:opacity-20"
                >
                  ▼
                </button>
              </div>
            </li>
            {(layer.selections ?? []).map((source) => (
              <li key={source.id} className={`py-1 pl-9 pr-3 ${props.activeSelectionId === source.id ? 'bg-accent-500/15' : ''}`}>
                <button type="button" disabled={props.busy}
                  title={source.kind === 'bubble' ? 'Selection only. Filling a whole balloon may erase its outline or artwork.' : 'Temporarily use this mask; drawing copies it into the user selection.'}
                  onClick={() => props.onSelectSource(source)}
                  className="flex w-full items-center gap-1.5 text-left text-[10px] text-ink-400 hover:text-ink-0 disabled:opacity-40">
                  <Scan size={11} className="shrink-0" />
                  <span className="truncate">Selection · {source.name}</span>
                </button>
              </li>
            ))}
            </Fragment>
          )
        })}
      </ul>

      <section className="border-t border-ink-800 px-4 py-3">
        <div className="flex items-center justify-between">
          <span className={labelClass}>Export PNG</span>
          <span className="font-mono text-[9px] text-ink-600">embed-v3/</span>
        </div>
        <div className="mt-2 flex items-center gap-1.5">
          <div className="flex rounded-md border border-ink-700 p-0.5">
            {(['page', 'all'] as const).map((scope) => (
              <button
                key={scope}
                type="button"
                onClick={() => props.onExportScope(scope)}
                className={`rounded px-2 py-0.5 text-[10px] transition ${
                  props.exportScope === scope
                    ? 'bg-accent-500/20 text-accent-300'
                    : 'text-ink-400 hover:text-ink-100'
                }`}
              >
                {scope === 'page' ? 'This page' : 'All pages'}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={props.onExport}
            disabled={props.busy}
            className="ml-auto flex items-center gap-1 rounded-md bg-accent-500 px-3 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
          >
            <Download size={12} /> Export
          </button>
        </div>
        {props.exportStatus && (
          <p className="mt-1.5 text-[9px] leading-snug text-ink-600">
            {props.exportStatus.existing} of {props.exportStatus.total} target file(s) already exist in{' '}
            <span className="font-mono">{props.exportStatus.dir}</span>
          </p>
        )}
        {props.exportStatus && props.exportStatus.unaccepted > 0 && (
          <p className="mt-1 text-[9px] leading-snug text-amber-300 light:text-amber-700">
            {props.exportStatus.unaccepted} unaccepted text layer(s) will not be rasterised.
          </p>
        )}
        <div className="mt-2 border-t border-ink-800 pt-2">
          <div className="flex items-center justify-between">
            <span className={labelClass}>LabelPlus · unaccepted text</span>
            <span className="font-mono text-[9px] text-ink-600">all pages</span>
          </div>
          <button
            type="button"
            onClick={props.onExportLabelPlus}
            disabled={props.busy || props.labelPlusBusy}
            title="Write embed-v3/labelplus.txt with every unaccepted text layer"
            className="mt-1.5 flex w-full items-center justify-center gap-1.5 rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-300 transition hover:border-accent-500 hover:text-ink-0 disabled:opacity-40"
          >
            {props.labelPlusBusy ? <Loader2 size={12} className="animate-spin" /> : <FileText size={12} />}
            Export LabelPlus
          </button>
        </div>
      </section>
    </aside>
  )
}
