import { FolderOpen, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { RecentWorkspaces } from './RecentWorkspaces'
import { ThemeToggle } from './ThemeToggle'

type Props = {
  busy: boolean
  onPickFolder: () => void
  onOpenPath: (path: string) => void
}

export function Landing({ busy, onPickFolder, onOpenPath }: Props) {
  const [path, setPath] = useState('')

  return (
    <div className="relative grid h-full place-items-center bg-ink-950 p-8">
      <div className="absolute right-4 top-4">
        <ThemeToggle />
      </div>
      <div className="w-full max-w-[560px]">
        <div className="mb-8 flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-lg bg-accent-500/15 text-[17px] font-black text-accent-400">
            M
          </div>
          <div>
            <h1 className="text-lg font-semibold text-ink-0">Manga Translation Utilities</h1>
            <p className="text-[12px] text-ink-400">
              Local workspace tooling for scanned manga — starts with rotate &amp; crop.
            </p>
          </div>
        </div>

        <div className="rounded-xl border border-ink-800 bg-ink-900 p-5">
          <h2 className="text-[13px] font-semibold text-ink-0">Open a workspace</h2>
          <p className="mt-1 text-[12px] leading-relaxed text-ink-400">
            Pick the folder that contains your scans. Pages are read from{' '}
            <code className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[11px] text-ink-300">scan/</code>{' '}
            (or the folder itself) and results are written to{' '}
            <code className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[11px] text-ink-300">cut/</code>. Progress
            is stored in <code className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[11px] text-ink-300">project.json</code>.
          </p>

          <button
            type="button"
            onClick={onPickFolder}
            disabled={busy}
            className="mt-4 flex w-full items-center justify-center gap-2 rounded-lg bg-accent-500 px-4 py-2.5 text-sm font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
          >
            {busy ? <Loader2 size={16} className="animate-spin" /> : <FolderOpen size={16} />}
            Choose workspace folder
          </button>

          <div className="my-4 flex items-center gap-3 text-[10px] uppercase tracking-wide text-ink-600">
            <span className="h-px flex-1 bg-ink-800" />
            or paste a path
            <span className="h-px flex-1 bg-ink-800" />
          </div>

          <form
            className="flex gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              if (path.trim()) onOpenPath(path.trim())
            }}
          >
            <input
              value={path}
              onChange={(event) => setPath(event.target.value)}
              placeholder="C:\\scans\\volume-01"
              spellCheck={false}
              className="flex-1 rounded-md border border-ink-700 bg-ink-850 px-3 py-2 font-mono text-[12px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500"
            />
            <button
              type="submit"
              disabled={busy || !path.trim()}
              className="rounded-md border border-ink-600 px-3 py-2 text-[12px] font-medium text-ink-300 transition hover:border-ink-400 hover:text-ink-0 disabled:opacity-40"
            >
              Open
            </button>
          </form>
          <RecentWorkspaces busy={busy} onSelect={onOpenPath} />
        </div>

        <p className="mt-4 text-center text-[11px] text-ink-600">
          Runs entirely on this machine · backend on 127.0.0.1:8000
        </p>
      </div>
    </div>
  )
}
