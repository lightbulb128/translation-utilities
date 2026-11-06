import { ArrowLeft, ChevronLeft, ChevronRight, FolderOpen } from 'lucide-react'
import type { ReactNode } from 'react'
import type { TranslatePageInfo, TranslateWorkspaceInfo } from '../api'
import { LabelPlusExport } from './LabelPlusExport'
import { Link } from './Link'
import { ThemeToggle } from './ThemeToggle'

type Props = {
  info: TranslateWorkspaceInfo
  page: TranslatePageInfo
  index: number
  saving: boolean
  dirty: boolean
  onOpenFolder: () => void
  onPrev: () => void
  onNext: () => void
  children?: ReactNode
}

export function TranslateTopBar({
  info,
  page,
  index,
  saving,
  dirty,
  onOpenFolder,
  onPrev,
  onNext,
  children,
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
            <div className="max-w-[180px] truncate text-[10px] uppercase tracking-wide text-ink-400">
              Translate · {page.name}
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

        <div className="ml-auto flex items-center gap-1">
          <LabelPlusExport />
          <div className="mx-1 h-5 w-px bg-ink-800" />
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
      {children}
    </header>
  )
}

function shortPath(path: string) {
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.length <= 2 ? path : `…/${parts.slice(-2).join('/')}`
}
