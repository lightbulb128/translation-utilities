import { ArrowLeft, ChevronLeft, ChevronRight, Download, FolderOpen, Loader2 } from 'lucide-react'
import type { Job, WorkspaceInfo } from '../api'
import { JobBar } from './JobBar'
import { Link } from './Link'
import { ThemeToggle } from './ThemeToggle'

type Props = {
  info: WorkspaceInfo
  index: number
  total: number
  saving: boolean
  busy: boolean
  job: Job | null
  onOpenFolder: () => void
  onPrev: () => void
  onNext: () => void
  onExportAll: () => void
}

export function TopBar({
  info,
  index,
  total,
  saving,
  busy,
  job,
  onOpenFolder,
  onPrev,
  onNext,
  onExportAll,
}: Props) {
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
            <div className="text-[10px] uppercase tracking-wide text-ink-400">Align &amp; Crop</div>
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

        <div className="ml-auto flex items-center gap-1">
          <ThemeToggle />
          <div className="mx-1 h-5 w-px bg-ink-800" />
          <button
            type="button"
            onClick={onPrev}
            disabled={index <= 0}
            className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-30"
          >
            <ChevronLeft size={16} />
          </button>
          <span className="min-w-[52px] text-center text-[11px] font-medium text-ink-300">
            {index + 1} / {total}
          </span>
          <button
            type="button"
            onClick={onNext}
            disabled={index >= total - 1}
            className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-30"
          >
            <ChevronRight size={16} />
          </button>
        </div>

        <div className="mx-1 h-6 w-px bg-ink-800" />

        <span className="flex w-[62px] items-center gap-1 text-[10px] text-ink-400">
          {saving ? (
            <>
              <Loader2 size={11} className="animate-spin" /> saving
            </>
          ) : (
            'saved'
          )}
        </span>

        <button
          type="button"
          onClick={onExportAll}
          disabled={busy}
          className="flex items-center gap-1.5 rounded-md bg-accent-500 px-3 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
        >
          <Download size={13} />
          Export all
        </button>
      </div>

      <JobBar job={job} keepResult />
    </header>
  )
}

function shortPath(path: string) {
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.length <= 2 ? path : `…/${parts.slice(-2).join('/')}`
}
