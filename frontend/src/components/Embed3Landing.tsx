import { FolderOpen, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { RecentWorkspaces } from './RecentWorkspaces'
import { ThemeToggle } from './ThemeToggle'

type Props = {
  busy: boolean
  error: string | null
  onPickFolder: () => void
  onOpenPath: (path: string) => void
}

export function Embed3Landing({ busy, error, onPickFolder, onOpenPath }: Props) {
  const [path, setPath] = useState('')

  return (
    <div className="relative grid h-full place-items-center overflow-y-auto bg-ink-950 p-8">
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
            <p className="text-[12px] text-ink-400">Selection-based cleanup and cached text rendering</p>
          </div>
        </div>

        <div className="rounded-xl border border-ink-800 bg-ink-900 p-5">
          <h2 className="text-[13px] font-semibold text-ink-0">Open a workspace</h2>
          <p className="mt-1 text-[12px] leading-relaxed text-ink-400">
            Pages are read from <code className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[11px] text-ink-300">raw/</code>{' '}
            and finished PNGs are written to{' '}
            <code className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[11px] text-ink-300">embed-v3/</code>.
            Fonts are read from the repository&apos;s{' '}
            <code className="rounded bg-ink-850 px-1 py-0.5 font-mono text-[11px] text-ink-300">.fonts/</code> folder.
          </p>
          {error ? (
            <p
              role="alert"
              className="mt-3 rounded border border-red-500/30 bg-red-500/10 px-2 py-1.5 text-[11px] text-red-300 light:text-red-700"
            >
              {error}
            </p>
          ) : null}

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
              placeholder="C:\\manga\\volume-01"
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
