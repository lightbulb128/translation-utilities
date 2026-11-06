import { ArrowLeft, ChevronLeft, ChevronRight, Eraser, FolderOpen, MousePointer2, Scan, Sparkles } from 'lucide-react'
import type { EmbedPageInfo, EmbedWorkspaceInfo, Job } from '../api'
import type { EmbedTool } from './EmbedCanvas'
import { Link } from './Link'
import { ThemeToggle } from './ThemeToggle'

type Props = {
  info: EmbedWorkspaceInfo
  page: EmbedPageInfo
  index: number
  tool: EmbedTool
  brushSize: number
  tint: boolean
  pendingCount: number
  job: Job | null
  dirty: boolean
  saving: boolean
  onTool: (tool: EmbedTool) => void
  onBrushSize: (value: number) => void
  onToggleTint: () => void
  onClearRegions: () => void
  onRemoveRegions: () => void
  onCancelJob: () => void
  onPrev: () => void
  onNext: () => void
  onOpenFolder: () => void
}

const tools: { id: EmbedTool; label: string; icon: typeof MousePointer2 }[] = [
  { id: 'select', label: 'Select & move', icon: MousePointer2 },
  { id: 'erase', label: 'Erase patch pixels', icon: Eraser },
  { id: 'region', label: 'Box a region to clean', icon: Scan },
]

export function EmbedTopBar({
  info,
  page,
  index,
  tool,
  brushSize,
  tint,
  pendingCount,
  job,
  dirty,
  saving,
  onTool,
  onBrushSize,
  onToggleTint,
  onClearRegions,
  onRemoveRegions,
  onCancelJob,
  onPrev,
  onNext,
  onOpenFolder,
}: Props) {
  const busy = job !== null && (job.status === 'queued' || job.status === 'running')
  return (
    <header className="shrink-0 border-b border-ink-800 bg-ink-900">
      <div className="flex h-13 items-center gap-3 px-3">
        <Link
          to="/"
          title="Back to the index"
          ariaLabel="Back to the index"
          className="grid h-7 w-7 place-items-center rounded text-ink-400 transition hover:bg-ink-800 hover:text-ink-0"
        >
          <ArrowLeft size={14} />
        </Link>
        <div className="flex items-center gap-2">
          <div className="grid h-7 w-7 place-items-center rounded bg-accent-500/15 text-accent-400">
            <span className="text-[13px] font-black">M</span>
          </div>
          <div className="leading-tight">
            <div className="text-[13px] font-semibold text-ink-0">Manga Translation</div>
            <div className="max-w-[190px] truncate text-[10px] uppercase tracking-wide text-ink-400">
              Embed · {page.name}
            </div>
          </div>
        </div>

        <div className="mx-2 h-6 w-px bg-ink-800" />

        <button
          type="button"
          onClick={onOpenFolder}
          title={info.root}
          className="flex min-w-0 items-center gap-2 rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
        >
          <FolderOpen size={13} className="shrink-0" />
          <span className="truncate font-mono">{shortPath(info.root)}</span>
          <span className="shrink-0 text-ink-400">{info.pages.length}p</span>
        </button>

        <div className="mx-1 h-6 w-px bg-ink-800" />

        <div className="flex items-center gap-1 rounded-md border border-ink-800 bg-ink-950/40 p-0.5">
          {tools.map((entry) => {
            const Icon = entry.icon
            return (
              <button
                key={entry.id}
                type="button"
                onClick={() => onTool(entry.id)}
                title={entry.label}
                className={`grid h-7 w-7 place-items-center rounded transition ${
                  tool === entry.id ? 'bg-accent-500/20 text-accent-300' : 'text-ink-400 hover:bg-ink-800 hover:text-ink-0'
                }`}
              >
                <Icon size={15} />
              </button>
            )
          })}
        </div>

        {tool === 'erase' && (
          <label className="flex items-center gap-2 text-[11px] text-ink-400">
            <span>Brush</span>
            <input
              type="range"
              min={4}
              max={400}
              step={2}
              value={brushSize}
              onChange={(event) => onBrushSize(Number(event.target.value))}
              className="w-28 accent-accent-500"
            />
            <span className="w-10 font-mono text-ink-300">{Math.round(brushSize)}</span>
          </label>
        )}

        <button
          type="button"
          onClick={onToggleTint}
          className={`rounded-md border px-2 py-1 text-[10px] uppercase tracking-wide transition ${
            tint
              ? 'border-rose-500/50 bg-rose-500/10 text-rose-300 light:text-rose-700'
              : 'border-ink-700 text-ink-400 hover:border-ink-500 hover:text-ink-0'
          }`}
          title="Tint the selected patch warm and the layers below cool"
        >
          Tint
        </button>

        <div className="mx-1 h-6 w-px bg-ink-800" />

        {busy ? (
          <div className="flex items-center gap-2 text-[11px] text-ink-300">
            <Sparkles size={13} className="animate-pulse text-accent-400" />
            <span className="max-w-[180px] truncate">{job?.message || job?.current || 'working…'}</span>
            <span className="font-mono text-ink-500">
              {job ? `${job.done}/${job.total || '?'}` : ''}
            </span>
            <button
              type="button"
              onClick={onCancelJob}
              className="rounded border border-ink-700 px-1.5 py-0.5 text-[10px] text-ink-300 hover:border-rose-500 hover:text-rose-300"
            >
              Cancel
            </button>
          </div>
        ) : pendingCount > 0 ? (
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-ink-300">{pendingCount} region(s) queued</span>
            <button
              type="button"
              onClick={onRemoveRegions}
              className="flex items-center gap-1 rounded-md bg-accent-500 px-2 py-1 text-[11px] font-semibold text-on-accent hover:bg-accent-400"
            >
              <Sparkles size={12} /> Remove text
            </button>
            <button
              type="button"
              onClick={onClearRegions}
              className="rounded-md border border-ink-700 px-2 py-1 text-[11px] text-ink-300 hover:border-ink-500 hover:text-ink-0"
            >
              Clear
            </button>
          </div>
        ) : (
          <span className="text-[11px] text-ink-500">Box regions with the scan tool to clean them</span>
        )}

        <div className="ml-auto flex items-center gap-1">
          <ThemeToggle />
          <div className="mx-1 h-5 w-px bg-ink-800" />
          <button
            type="button"
            onClick={onPrev}
            disabled={index <= 0}
            aria-label="Previous page"
            className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-30"
          >
            <ChevronLeft size={16} />
          </button>
          <span className="min-w-[58px] text-center text-[11px] font-medium text-ink-300">
            {index + 1} / {info.pages.length}
          </span>
          <button
            type="button"
            onClick={onNext}
            disabled={index >= info.pages.length - 1}
            aria-label="Next page"
            className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-30"
          >
            <ChevronRight size={16} />
          </button>
        </div>

        <div className="mx-1 h-6 w-px bg-ink-800" />
        <span className="w-[66px] text-[10px] text-ink-400">
          {saving ? 'saving…' : dirty ? 'unsaved' : 'saved'}
        </span>
      </div>
    </header>
  )
}

function shortPath(path: string) {
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.length <= 2 ? path : `…/${parts.slice(-2).join('/')}`
}
