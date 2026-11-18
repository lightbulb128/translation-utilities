import { ArrowRight, Crop, FolderOpen, Languages, Loader2, PackageOpen, Sparkles, UploadCloud } from 'lucide-react'
import { useCallback, useEffect, useState, type ComponentType } from 'react'
import { api, type WorkspaceOverview, type WorkspacePhaseInfo } from '../api'
import { Link } from '../components/Link'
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
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadOverview = useCallback(async () => {
    setOverview(await api.workspaceOverview())
  }, [])

  useEffect(() => {
    let alive = true
    api
      .workspace()
      .then((workspace) => {
        if (!alive) return
        setRoot(workspace.root)
        api
          .workspaceOverview()
          .then((status) => {
            if (alive) setOverview(status)
          })
          .catch((error: unknown) => {
            if (alive) setError(error instanceof Error ? error.message : String(error))
          })
      })
      .catch((error: unknown) => {
        if (!alive) return
        setRoot(null)
        setOverview(null)
        const message = error instanceof Error ? error.message : String(error)
        if (message !== 'no workspace is open') setError(message)
      })
    return () => {
      alive = false
    }
  }, [])

  const openPath = useCallback(
    async (target: string) => {
      const trimmed = target.trim()
      if (!trimmed) return
      setBusy(true)
      setError(null)
      try {
        const workspace = await api.openWorkspace(trimmed)
        setRoot(workspace.root)
        await loadOverview()
        setPath('')
      } catch (error) {
        setError(error instanceof Error ? error.message : String(error))
      } finally {
        setBusy(false)
      }
    },
    [loadOverview],
  )

  const pickFolder = useCallback(async () => {
    setBusy(true)
    setError(null)
    try {
      const { path: picked } = await api.pickFolder()
      if (picked) {
        const workspace = await api.openWorkspace(picked)
        setRoot(workspace.root)
        await loadOverview()
        setPath('')
      }
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }, [loadOverview])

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
              disabled={busy}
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
              void openPath(path)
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
              disabled={busy || !path.trim()}
              className="rounded-md border border-ink-600 px-3 py-2 text-[12px] font-medium text-ink-300 transition hover:border-ink-400 hover:text-ink-0 disabled:opacity-40"
            >
              Open
            </button>
          </form>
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
            />
          ))}
        </div>

        <p className="mt-10 text-[11px] text-ink-600">
          Runs entirely on this machine · backend on 127.0.0.1:8000
        </p>
      </div>
    </div>
  )
}

function EntryCard({ entry, phase }: { entry: Entry; phase: WorkspacePhaseInfo | null }) {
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
      </div>
    </Link>
  )
}

