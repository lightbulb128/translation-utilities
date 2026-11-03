import { Eraser, Eye, EyeOff, ImageIcon, Layers, Plus, RefreshCw, Trash2, Type } from 'lucide-react'
import type {
  EmbedExportStatus,
  EmbedLayer,
  EmbedPageInfo,
  EmbedRasterLayer,
  EmbedServiceStatus,
  EmbedTextLayer,
  Job,
} from '../api'

type Props = {
  page: EmbedPageInfo
  layers: EmbedLayer[]
  selectedId: string | null
  status: EmbedServiceStatus | null
  job: Job | null
  dirty: boolean
  saving: boolean
  syncing: boolean
  exportFormat: 'psd' | 'png'
  exportScope: 'page' | 'all'
  exportStatus: EmbedExportStatus | null
  onSelect: (id: string | null) => void
  onChangeLayer: (id: string, patch: Partial<EmbedLayer>) => void
  onMoveLayer: (id: string, delta: number) => void
  onAddText: () => void
  onDelete: () => void
  onSync: () => void
  onExport: () => void
  onExportFormat: (format: 'psd' | 'png') => void
  onExportScope: (scope: 'page' | 'all') => void
  onUseEraser: () => void
}

const fieldClass =
  'w-full rounded-md border border-ink-700 bg-ink-850 px-2.5 py-2 text-[11px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500'
const labelClass = 'text-[10px] uppercase tracking-wide text-ink-500'

export function EmbedSidebar(props: Props) {
  const { layers, selectedId } = props
  const selected = layers.find((layer) => layer.id === selectedId) ?? null
  const ordered = [...layers].reverse()

  return (
    <aside className="flex h-full w-[336px] shrink-0 flex-col border-l border-ink-800 bg-ink-900">
      <div className="border-b border-ink-800 px-4 py-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-[12px] font-semibold text-ink-0">Layers</h2>
          <span className="font-mono text-[10px] text-ink-500">
            {props.page.width}×{props.page.height}
            {props.page.dpi ? ` · ${Math.round(props.page.dpi)} dpi` : ''}
          </span>
        </div>
        <div className="mt-2 flex gap-2">
          <button
            type="button"
            onClick={props.onAddText}
            className="flex flex-1 items-center justify-center gap-1 rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-300 hover:border-ink-500 hover:text-ink-0"
          >
            <Plus size={12} /> Text
          </button>
          <button
            type="button"
            onClick={props.onSync}
            disabled={props.syncing}
            title="Add a text layer for every translated bubble that has none yet"
            className="flex flex-1 items-center justify-center gap-1 rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-300 hover:border-ink-500 hover:text-ink-0 disabled:opacity-50"
          >
            <RefreshCw size={12} className={props.syncing ? 'animate-spin' : ''} /> Sync text
          </button>
        </div>
        {props.page.translatedCount > 0 && (
          <p className="mt-2 text-[10px] text-ink-500">
            {props.page.translatedCount} translated bubble(s) available from Step 4
          </p>
        )}
      </div>

      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        <ul className="divide-y divide-ink-850">
          {ordered.length === 0 && (
            <li className="px-4 py-6 text-center text-[11px] text-ink-500">
              No layers yet. Sync translated text, or box a region to clean.
            </li>
          )}
          {ordered.map((layer) => {
            const active = layer.id === selectedId
            const Icon = layer.kind === 'text' ? Type : ImageIcon
            const index = layers.indexOf(layer)
            return (
              <li key={layer.id} className={`flex items-center gap-2 px-3 py-1.5 ${active ? 'bg-ink-800' : ''}`}>
                <button
                  type="button"
                  onClick={() => props.onSelect(layer.id)}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left"
                >
                  <Icon size={13} className={layer.kind === 'text' ? 'text-accent-400' : 'text-emerald-400 light:text-emerald-600'} />
                  <span className={`truncate text-[11px] ${active ? 'text-ink-0' : 'text-ink-300'}`}>
                    {layer.name || (layer.kind === 'text' ? layer.text.split('\n')[0] || 'Text' : 'Patch')}
                  </span>
                  <span className="ml-auto shrink-0 font-mono text-[9px] text-ink-600">
                    {layer.kind === 'text' ? `${Math.round(layer.w)}×${Math.round(layer.h)}` : `${Math.round(layer.w)}×${Math.round(layer.h)}`}
                  </span>
                </button>
                <button
                  type="button"
                  title={layer.visible ? 'Hide layer' : 'Show layer'}
                  onClick={() => props.onChangeLayer(layer.id, { visible: !layer.visible })}
                  className="text-ink-500 hover:text-ink-0"
                >
                  {layer.visible ? <Eye size={13} /> : <EyeOff size={13} />}
                </button>
                <div className="flex flex-col">
                  <button
                    type="button"
                    title="Move up"
                    disabled={index === layers.length - 1}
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
            )
          })}
        </ul>

        {selected && (
          <div className="border-t border-ink-800 px-4 py-3">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-[11px] font-semibold text-ink-0">
                <Layers size={12} className="text-ink-400" />
                {selected.kind === 'text' ? 'Text layer' : 'Patch layer'}
              </span>
              <button
                type="button"
                onClick={props.onDelete}
                title="Delete layer"
                className="text-ink-500 hover:text-rose-400 light:hover:text-rose-600"
              >
                <Trash2 size={13} />
              </button>
            </div>

            <label className="mt-3 block">
              <span className={labelClass}>Name</span>
              <input
                className={`${fieldClass} mt-1`}
                value={selected.name}
                onChange={(event) => props.onChangeLayer(selected.id, { name: event.target.value })}
                placeholder={selected.kind === 'text' ? 'Text' : 'Patch'}
              />
            </label>

            {selected.kind === 'text' ? (
              <TextFields
                layer={selected}
                onChange={(patch) => props.onChangeLayer(selected.id, patch)}
              />
            ) : (
              <RasterFields
                layer={selected}
                onChange={(patch) => props.onChangeLayer(selected.id, patch)}
                onUseEraser={props.onUseEraser}
              />
            )}

            <div className="mt-3 grid grid-cols-2 gap-2">
              <NumberField
                label="X"
                value={selected.x}
                onChange={(value) => props.onChangeLayer(selected.id, { x: value })}
              />
              <NumberField
                label="Y"
                value={selected.y}
                onChange={(value) => props.onChangeLayer(selected.id, { y: value })}
              />
            </div>

            <label className="mt-3 block">
              <span className={labelClass}>Opacity</span>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={selected.opacity}
                onChange={(event) => props.onChangeLayer(selected.id, { opacity: Number(event.target.value) })}
                className="mt-1 w-full accent-accent-500"
              />
            </label>
          </div>
        )}
      </div>

      <div className="border-t border-ink-800 px-4 py-3">
        <div className="flex items-center justify-between">
          <h3 className="text-[11px] font-semibold text-ink-0">Export</h3>
          <span className="font-mono text-[9px] text-ink-500">
            {props.exportStatus ? `${props.exportStatus.existing}/${props.exportStatus.total} on disk` : ''}
          </span>
        </div>
        <div className="mt-2 flex gap-2">
          <select
            value={props.exportFormat}
            onChange={(event) => props.onExportFormat(event.target.value as 'psd' | 'png')}
            className={fieldClass}
          >
            <option value="psd">PSD (layered)</option>
            <option value="png">PNG (flattened)</option>
          </select>
          <select
            value={props.exportScope}
            onChange={(event) => props.onExportScope(event.target.value as 'page' | 'all')}
            className={fieldClass}
          >
            <option value="page">This page</option>
            <option value="all">All pages</option>
          </select>
        </div>
        <button
          type="button"
          onClick={props.onExport}
          disabled={props.saving || props.dirty}
          className="mt-2 w-full rounded-md bg-accent-500 px-3 py-2 text-[11px] font-semibold text-on-accent hover:bg-accent-400 disabled:opacity-40"
        >
          {props.exportFormat === 'psd' ? 'Export PSD' : 'Export PNG'}
        </button>
        <p className="mt-1.5 text-[10px] text-ink-500">
          {props.exportScope === 'all' ? 'Every page in raw/' : props.page.name}
          {props.exportStatus ? ` → ${props.exportStatus.dir}` : ''}
        </p>

        <ServiceStatusLine status={props.status} />
      </div>
    </aside>
  )
}

function TextFields({ layer, onChange }: { layer: EmbedTextLayer; onChange: (patch: Partial<EmbedTextLayer>) => void }) {
  return (
    <>
      <label className="mt-3 block">
        <span className={labelClass}>Text (each line is a column)</span>
        <textarea
          value={layer.text}
          onChange={(event) => onChange({ text: event.target.value })}
          rows={Math.min(8, Math.max(3, layer.text.split('\n').length + 1))}
          className={`${fieldClass} mt-1 resize-y font-[system-ui]`}
          spellCheck={false}
        />
      </label>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <NumberField
          label="Font size"
          value={Math.round(layer.fontSize * 10) / 10}
          step={0.5}
          onChange={(value) => onChange({ fontSize: Math.max(1, value) })}
        />
        <label className="block">
          <span className={labelClass}>Color</span>
          <div className="mt-1 flex items-center gap-2">
            <input
              type="color"
              value={layer.color}
              onChange={(event) => onChange({ color: event.target.value })}
              className="h-8 w-9 cursor-pointer rounded border border-ink-700 bg-ink-850"
            />
            <input
              value={layer.color}
              onChange={(event) => onChange({ color: event.target.value })}
              className={fieldClass}
            />
          </div>
        </label>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <NumberField
          label="Line height"
          value={layer.lineHeight}
          step={0.05}
          onChange={(value) => onChange({ lineHeight: Math.max(0.5, value) })}
        />
        <NumberField
          label="Column gap"
          value={layer.columnGap}
          step={0.02}
          onChange={(value) => onChange({ columnGap: Math.max(0, value) })}
        />
      </div>
    </>
  )
}

function RasterFields({
  layer,
  onChange,
  onUseEraser,
}: {
  layer: EmbedRasterLayer
  onChange: (patch: Partial<EmbedRasterLayer>) => void
  onUseEraser: () => void
}) {
  return (
    <>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <NumberField label="Width" value={layer.w} onChange={(value) => onChange({ w: Math.max(8, value) })} />
        <NumberField label="Height" value={layer.h} onChange={(value) => onChange({ h: Math.max(8, value) })} />
      </div>
      <button
        type="button"
        onClick={onUseEraser}
        className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-md border border-rose-500/40 bg-rose-500/10 px-2 py-1.5 text-[11px] text-rose-300 light:text-rose-700 hover:border-rose-400 hover:bg-rose-500/15"
      >
        <Eraser size={12} /> Erase pixels
      </button>
      <p className="mt-1.5 text-[10px] leading-relaxed text-ink-500">
        Erasing hides pixels behind a layer mask, so it stays reversible and becomes a Photoshop layer mask on export.
      </p>
    </>
  )
}

function NumberField({
  label,
  value,
  step = 1,
  onChange,
}: {
  label: string
  value: number
  step?: number
  onChange: (value: number) => void
}) {
  return (
    <label className="block">
      <span className={labelClass}>{label}</span>
      <input
        type="number"
        value={Number.isFinite(value) ? value : 0}
        step={step}
        onChange={(event) => {
          const parsed = Number(event.target.value)
          if (Number.isFinite(parsed)) onChange(parsed)
        }}
        className={`${fieldClass} mt-1`}
      />
    </label>
  )
}

function ServiceStatusLine({ status }: { status: EmbedServiceStatus | null }) {
  if (!status) return <p className="mt-2 text-[10px] text-ink-600">checking services…</p>
  const problems = [
    !status.comfyReachable ? 'ComfyUI unreachable' : null,
    status.workflowError,
    !status.fontReady ? 'font missing' : null,
  ].filter(Boolean) as string[]
  return (
    <div className="mt-2 space-y-1 text-[10px]">
      <p className={problems.length ? 'text-amber-400 light:text-amber-600' : 'text-emerald-400 light:text-emerald-600'}>
        {problems.length ? problems.join(' · ') : `ComfyUI ready · ${status.fontName}`}
      </p>
      {problems.length > 0 && status.message && <p className="text-ink-500">{status.message}</p>}
    </div>
  )
}
