import { ArrowRight, Crop, FolderOpen, Languages, Loader2, PackageOpen, RefreshCw, Sparkles, Trash2, UploadCloud } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ComponentType } from 'react'
import { api, type CacheUsage, type WorkspaceCache, type WorkspaceOverview, type WorkspacePhaseInfo } from '../api'
import { ConfirmAction } from '../components/ConfirmAction'
import { Link } from '../components/Link'
import { RecentWorkspaces } from '../components/RecentWorkspaces'
import { ThemeToggle } from '../components/ThemeToggle'

type Entry = {
  path: string
  phase: string
  title: string
  description: string
  icon: ComponentType<{ size?: number; strokeWidth?: number; className?: string }>
}

const ENTRIES: Entry[] = [
  {
    path: '/align',
    phase: 'align',
    title: 'Align & Crop',
    description: 'Rotate, crop and stretch raw scans into clean page images.',
    icon: Crop,
  },
  {
    path: '/translate',
    phase: 'translate',
    title: 'Translate',
    description: 'Mark text regions, annotate Japanese dialogue and enter translations.',
    icon: Languages,
  },
  {
    path: '/embed3',
    phase: 'embed3',
    title: 'Embed v3',
    description:
      'Selection-based cleanup and cached multi-font text layers, exported as flattened PNG pages.',
    icon: Sparkles,
  },
  {
    path: '/organize',
    phase: 'organize',
    title: 'Organize',
    description: 'Check grayscale, compress, split censored pages and merge batches for upload.',
    icon: PackageOpen,
  },
  {
    path: '/upload',
    phase: 'upload',
    title: 'Upload',
    description:
      'Send finished pages to Bilibili, Xiaohongshu or E-Hentai, with optional draft creation.',
    icon: UploadCloud,
  },
]

export function HomePage() {
  const [root, setRoot] = useState<string | null>(null)
  const [overview, setOverview] = useState<WorkspaceOverview | null>(null)
  const [path, setPath] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [cache, setCache] = useState<WorkspaceCache | null>(null)
  const [cacheLoading, setCacheLoading] = useState(false)
  const [clearing, setClearing] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const [cacheMessage, setCacheMessage] = useState<string | null>(null)
  const summaryRequest = useRef(0)

  const loadSummary = useCallback(async (expectedRoot: string) => {
    const request = ++summaryRequest.current
    setCacheLoading(true)
    try {
      const overview = await api.workspaceOverview()
      const cache = await api.workspaceCache()
      if (request !== summaryRequest.current) return
      if (overview.root !== expectedRoot || cache.root !== expectedRoot) {
        setCache(null)
        setOverview(null)
        throw new Error('The workspace changed. Reopen it to refresh the summary.')
      }
      setOverview(overview)
      setCache(cache)
    } finally {
      if (request === summaryRequest.current) setCacheLoading(false)
    }
  }, [])

  useEffect(() => {
    let alive = true
    api
      .workspace()
      .then(async (workspace) => {
        if (!alive) return
        setRoot(workspace.root)
        await loadSummary(workspace.root)
      })
      .catch((error: unknown) => {
        if (!alive) return
        const message = error instanceof Error ? error.message : String(error)
        if (message === 'no workspace is open') {
          setRoot(null)
          setOverview(null)
          setCache(null)
        } else setError(message)
      })
      .finally(() => {
        if (alive) setBusy(false)
      })
    return () => {
      alive = false
      summaryRequest.current += 1
    }
  }, [loadSummary])

  const openPath = useCallback(
    async (target: string) => {
      const trimmed = target.trim()
      if (!trimmed) return
      setBusy(true)
      setError(null)
      try {
        const workspace = await api.openWorkspace(trimmed)
        setRoot(workspace.root)
        setOverview(null)
        setCache(null)
        setCacheMessage(null)
        await loadSummary(workspace.root)
        setPath('')
      } catch (error) {
        setError(error instanceof Error ? error.message : String(error))
      } finally {
        setBusy(false)
      }
    },
    [loadSummary],
  )

  const pickFolder = useCallback(async () => {
    setBusy(true)
    setError(null)
    try {
      const { path: picked } = await api.pickFolder()
      if (picked) {
        const workspace = await api.openWorkspace(picked)
        setRoot(workspace.root)
        setOverview(null)
        setCache(null)
        setCacheMessage(null)
        await loadSummary(workspace.root)
        setPath('')
      }
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }, [loadSummary])

  const refreshCache = async () => {
    if (!root) return
    setError(null)
    setCacheMessage(null)
    try {
      await loadSummary(root)
    } catch (error) {
      setCache(null)
      setError(error instanceof Error ? error.message : String(error))
    }
  }

  const clearCache = async () => {
    if (!root || clearing) return
    setClearing(true)
    setError(null)
    setCacheMessage(null)
    try {
      const result = await api.clearWorkspaceCache(root)
      setCache(result.remaining)
      const errors = [...result.errors, ...result.remaining.errors]
      if (errors.length) setError(`Cache cleanup was incomplete: ${[...new Set(errors)].join('; ')}`)
      setCacheMessage(
        `${errors.length ? 'Removed' : 'Cleared'} ${formatFiles(result.deleted.files)} · ${formatBytes(result.deleted.bytes)}${errors.length ? ' before errors occurred.' : '.'}`,
      )
    } catch (error) {
      setCache(null)
      setError(error instanceof Error ? error.message : String(error))
    } finally {
      setClearing(false)
      setConfirmClear(false)
    }
  }

  const controlsBusy = busy || clearing || cacheLoading

  return (
    <div className="scroll-thin h-full overflow-y-auto bg-ink-950">
      <div className="mx-auto w-full max-w-[880px] px-8 py-14">
        <header className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-lg bg-accent-500/15 text-[17px] font-black text-accent-400">
            M
          </div>
          <div>
            <h1 className="text-lg font-semibold text-ink-0">Manga Translation Utilities</h1>
            <p className="text-[12px] text-ink-400">
              Local workspace tooling for scanned manga. Pick a page to start.
            </p>
          </div>
          <div className="ml-auto">
            <ThemeToggle />
          </div>
        </header>

        <section className="mt-8 rounded-xl border border-ink-800 bg-ink-900 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-[13px] font-semibold text-ink-0">Workspace</h2>
              <p
                className="mt-1 truncate font-mono text-[11px] text-ink-300"
                title={root ?? undefined}
              >
                {root ?? 'No workspace open'}
              </p>
            </div>
            <button
              type="button"
              onClick={pickFolder}
              disabled={controlsBusy}
              className="flex shrink-0 items-center gap-2 rounded-md bg-accent-500 px-3 py-2 text-[12px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
            >
              {busy ? <Loader2 size={14} className="animate-spin" /> : <FolderOpen size={14} />}
              {root ? 'Change folder' : 'Choose folder'}
            </button>
          </div>
          <form
            className="mt-3 flex gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              if (!controlsBusy) void openPath(path)
            }}
          >
            <input
              value={path}
              onChange={(event) => setPath(event.target.value)}
              placeholder="C:\\manga\\volume-01"
              spellCheck={false}
              aria-label="Workspace path"
              className="min-w-0 flex-1 rounded-md border border-ink-700 bg-ink-850 px-3 py-2 font-mono text-[11px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500"
            />
            <button
              type="submit"
              disabled={controlsBusy || !path.trim()}
              className="rounded-md border border-ink-600 px-3 py-2 text-[12px] font-medium text-ink-300 transition hover:border-ink-400 hover:text-ink-0 disabled:opacity-40"
            >
              Open
            </button>
          </form>
          <RecentWorkspaces busy={controlsBusy} onSelect={(recentPath) => void openPath(recentPath)} />
          {root ? (
            <div className="mt-3 border-t border-ink-800 pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[11px] text-ink-400" aria-live="polite">
                  Workspace cache: {cacheLoading ? 'Calculating…' : cache ? `${formatBytes(cache.total.bytes)} · ${formatFiles(cache.total.files)}${cache.errors.length ? ' (incomplete)' : ''}` : 'Unavailable'}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void refreshCache()}
                    disabled={controlsBusy}
                    title="Refresh workspace and cache usage"
                    aria-label="Refresh workspace and cache usage"
                    className="rounded p-1.5 text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-40"
                  >
                    <RefreshCw size={13} className={cacheLoading ? 'animate-spin' : ''} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmClear(true)}
                    disabled={controlsBusy || !cache || cache.total.files === 0 || cache.busy || cache.errors.length > 0}
                    className="flex items-center gap-1.5 rounded-md border border-ink-700 px-2.5 py-1.5 text-[11px] text-ink-300 hover:border-ink-500 hover:text-ink-0 disabled:opacity-40"
                  >
                    <Trash2 size={12} />
                    Clear cache
                  </button>
                </div>
              </div>
              {cache?.busy ? (
                <p className="mt-1 text-[10px] text-ink-500">Work is in progress. Refresh when it finishes to clear the cache.</p>
              ) : null}
              {cacheMessage ? <p role="status" className="mt-1 text-[11px] text-ink-300">{cacheMessage}</p> : null}
              {cache?.errors.length ? <p role="alert" className="mt-1 text-[11px] text-red-300 light:text-red-700">{cache.errors.join('; ')}</p> : null}
            </div>
          ) : null}
          {error ? (
            <p
              role="alert"
              className="mt-2 rounded border border-red-500/30 bg-red-500/10 px-2 py-1.5 text-[11px] text-red-300 light:text-red-700"
            >
              {error}
            </p>
          ) : null}
        </section>

        <div className="mt-6 flex flex-col gap-3">
          {ENTRIES.map((entry) => (
            <EntryCard
              key={entry.path}
              entry={entry}
              phase={overview?.phases[entry.phase] ?? null}
              cache={cache?.phases[entry.phase] ?? null}
            />
          ))}
        </div>

        <p className="mt-10 text-[11px] text-ink-600">
          Runs entirely on this machine · backend on 127.0.0.1:8000
        </p>
      </div>
      {confirmClear && root && cache ? (
        <ConfirmAction
          title="Clear workspace cache?"
          message={
            <>
              Remove {formatFiles(cache.total.files)} ({formatBytes(cache.total.bytes)}) from {root}?
              {' '}This includes raw AI response history and import previews. Saved settings, annotations,
              edits and exports stay unchanged. Shared fonts, models and logins are not touched.
              Caches may need to be regenerated later.
            </>
          }
          confirmLabel={clearing ? 'Clearing…' : 'Clear cache'}
          busy={clearing}
          onCancel={() => setConfirmClear(false)}
          onConfirm={() => void clearCache()}
        />
      ) : null}
    </div>
  )
}

function EntryCard({ entry, phase, cache }: { entry: Entry; phase: WorkspacePhaseInfo | null; cache: CacheUsage | null }) {
  const Icon = entry.icon
  return (
    <Link
      to={entry.path}
      className="group flex items-center gap-4 rounded-xl border border-ink-800 bg-ink-900 p-4 transition hover:border-accent-500/60 hover:bg-ink-850"
    >
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-accent-500/15 text-accent-400">
        <Icon size={18} strokeWidth={1.8} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5">
          <span className="text-[13px] font-semibold text-ink-0">{entry.title}</span>
          <ArrowRight
            size={13}
            className="text-ink-600 transition group-hover:translate-x-0.5 group-hover:text-accent-400"
          />
        </div>
        <p className="mt-0.5 text-[11px] leading-relaxed text-ink-400">{entry.description}</p>
        {phase ? (
          <p
            className={`mt-1.5 flex items-start gap-1.5 text-[10px] leading-relaxed ${
              phase.ready ? 'text-emerald-300 light:text-emerald-700' : 'text-ink-500'
            }`}
          >
            <span
              className={`mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full ${
                phase.ready ? 'bg-emerald-400' : 'bg-ink-600'
              }`}
            />
            <span className="min-w-0">{phase.detail}</span>
          </p>
        ) : null}
        {cache ? (
          <p className="mt-1 text-[10px] text-ink-500">
            {entry.phase === 'organize' ? 'No disposable cache' : `Cache: ${formatBytes(cache.bytes)} · ${formatFiles(cache.files)}`}
          </p>
        ) : null}
      </div>
    </Link>
  )
}

function formatFiles(count: number): string {
  return `${count.toLocaleString()} ${count === 1 ? 'file' : 'files'}`
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KiB', 'MiB', 'GiB', 'TiB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)) - 1, units.length - 1)
  return `${(bytes / 1024 ** (index + 1)).toFixed(1)} ${units[index]}`
}
