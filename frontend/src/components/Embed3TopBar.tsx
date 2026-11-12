import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Crop,
  Eraser,
  FolderOpen,
  ImageIcon,
  Languages,
  Loader2,
  MousePointer2,
  Redo2,
  RefreshCw,
  Scan,
  Type,
  Undo2,
} from 'lucide-react'
import type { Embed3PageInfo, Embed3WorkspaceInfo, Job } from '../api'
import { Link } from './Link'
import { ThemeToggle } from './ThemeToggle'
import type { Embed3Tool } from './Embed3Canvas'

type Props = {
  info: Embed3WorkspaceInfo
  page: Embed3PageInfo
  index: number
  tool: Embed3Tool
  showOriginal: boolean
  showAnnotations: boolean
  dirty: boolean
  saving: boolean
  canUndo: boolean
  canRedo: boolean
  renderingAll: boolean
  job: Job | null
  onTool: (tool: Embed3Tool) => void
  onToggleOriginal: () => void
  onToggleAnnotations: () => void
  onUndo: () => void
  onRedo: () => void
  onRenderAll: () => void
  onPrev: () => void
  onNext: () => void
  onOpenFolder: () => void
}

const TOOLS: { id: Embed3Tool; label: string; icon: typeof MousePointer2 }[] = [
  { id: 'select', label: 'Select / move text', icon: MousePointer2 },
  { id: 'bubble', label: 'Bubble selection (click paper)', icon: Scan },
  { id: 'rect', label: 'Rectangle selection', icon: Crop },
  { id: 'text', label: 'Place new text', icon: Type },
  { id: 'erase', label: 'Erase raster edits (brush)', icon: Eraser },
]

export function Embed3TopBar(props: Props) {
  const { info, page, index, tool, job } = props
  const busy = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  return (
    <header className="shrink-0 border-b border-ink-800 bg-ink-900">
      <div className="flex h-13 items-center gap-2 px-3">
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
            <div className="max-w-[200px] truncate text-[10px] uppercase tracking-wide text-ink-400">
              Embed v3 · {page.name}
            </div>
          </div>
        </div>

        <div className="mx-1 h-6 w-px bg-ink-800" />

        <div className="flex items-center gap-1 rounded-md border border-ink-800 bg-ink-950/40 p-0.5">
          {TOOLS.map((entry) => {
            const Icon = entry.icon
            return (
              <button
                key={entry.id}
                type="button"
                onClick={() => props.onTool(entry.id)}
                title={entry.label}
                className={`grid h-7 w-7 place-items-center rounded transition ${
                  tool === entry.id
                    ? 'bg-accent-500/20 text-accent-300'
                    : 'text-ink-400 hover:bg-ink-800 hover:text-ink-0'
                }`}
              >
                <Icon size={15} />
              </button>
            )
          })}
        </div>

        <div className="mx-1 h-6 w-px bg-ink-800" />

        <button
          type="button"
          onClick={props.onUndo}
          disabled={!props.canUndo}
          title="Undo (Ctrl+Z)"
          className="grid h-7 w-7 place-items-center rounded text-ink-400 transition hover:bg-ink-800 hover:text-ink-0 disabled:opacity-25"
        >
          <Undo2 size={14} />
        </button>
        <button
          type="button"
          onClick={props.onRedo}
          disabled={!props.canRedo}
          title="Redo (Ctrl+Shift+Z)"
          className="grid h-7 w-7 place-items-center rounded text-ink-400 transition hover:bg-ink-800 hover:text-ink-0 disabled:opacity-25"
        >
          <Redo2 size={14} />
        </button>

        <button
          type="button"
          onClick={props.onRenderAll}
          disabled={props.renderingAll || busy}
          title="Render every text layer whose cache is stale (edits render automatically)"
          className="flex items-center gap-1 rounded-md border border-ink-700 px-2 py-1 text-[10px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0 disabled:opacity-40"
        >
          {props.renderingAll ? <Loader2 size={11} className="animate-spin" /> : <RefreshCw size={11} />}
          Render pending
        </button>

        <div className="mx-1 h-6 w-px bg-ink-800" />

        <button
          type="button"
          onClick={props.onToggleOriginal}
          title={props.showOriginal ? 'Showing the source scan' : 'Showing the cleaned preview'}
          className={`flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] transition ${
            props.showOriginal
              ? 'border-amber-500/50 bg-amber-500/10 text-amber-300 light:text-amber-700'
              : 'border-ink-700 text-ink-300 hover:border-ink-500 hover:text-ink-0'
          }`}
        >
          <ImageIcon size={11} /> Original
        </button>
        <button
          type="button"
          onClick={props.onToggleAnnotations}
          title="Show the Step 4 annotation boxes"
          className={`flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] transition ${
            props.showAnnotations
              ? 'border-accent-500/50 bg-accent-500/10 text-accent-300'
              : 'border-ink-700 text-ink-300 hover:border-ink-500 hover:text-ink-0'
          }`}
        >
          <Languages size={11} /> Boxes
        </button>

        <div className="ml-auto flex items-center gap-1">
          <span className="mr-1 text-[10px] text-ink-500">
            {props.saving ? 'saving…' : props.dirty ? 'unsaved' : 'saved'}
          </span>
          <button
            type="button"
            onClick={props.onOpenFolder}
            title={info.root}
            className="flex max-w-[180px] items-center gap-1.5 rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[10px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
          >
            <FolderOpen size={11} className="shrink-0" />
            <span className="truncate font-mono">{shortPath(info.root)}</span>
          </button>
          <button
            type="button"
            onClick={props.onPrev}
            disabled={index <= 0}
            title="Previous page"
            aria-label="Previous page"
            className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-25"
          >
            <ChevronLeft size={14} />
          </button>
          <span className="min-w-[54px] text-center font-mono text-[10px] text-ink-400">
            {index >= 0 ? index + 1 : '–'}/{info.pages.length}
          </span>
          <button
            type="button"
            onClick={props.onNext}
            disabled={index < 0 || index >= info.pages.length - 1}
            title="Next page"
            aria-label="Next page"
            className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-25"
          >
            <ChevronRight size={14} />
          </button>
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}

function shortPath(path: string) {
  const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
  return parts.length <= 2 ? path : `…/${parts.slice(-2).join('/')}`
}
