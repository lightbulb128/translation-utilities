import { ArrowRight, Crop, Languages, Layers, Sparkles } from 'lucide-react'
import type { ComponentType } from 'react'
import { Link } from '../components/Link'
import { ThemeToggle } from '../components/ThemeToggle'

type Entry = {
  path: string
  step: string
  title: string
  description: string
  icon: ComponentType<{ size?: number; strokeWidth?: number; className?: string }>
  status: 'ready' | 'soon' | 'out-of-scope'
}

const ENTRIES: Entry[] = [
  {
    path: '/align',
    step: 'Step 2',
    title: 'Align & Crop',
    description: 'Rotate, crop and stretch raw scans into clean page images.',
    icon: Crop,
    status: 'ready',
  },
  {
    path: '/clean',
    step: 'Step 3',
    title: 'Clean',
    description: 'Out of scope: levels and noise removal are better done with a Photoshop batch.',
    icon: Sparkles,
    status: 'out-of-scope',
  },
  {
    path: '/translate',
    step: 'Step 4',
    title: 'Translate',
    description: 'Mark text regions, annotate Japanese dialogue and enter translations.',
    icon: Languages,
    status: 'ready',
  },
  {
    path: '/embed',
    step: 'Step 5',
    title: 'Embed',
    description: 'Wipe background text with patches, typeset the translation, export layered PSDs.',
    icon: Layers,
    status: 'ready',
  },
]

export function HomePage() {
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

        <div className="mt-10 grid gap-3 sm:grid-cols-2">
          {ENTRIES.map((entry) => (
            <EntryCard key={entry.path} entry={entry} />
          ))}
        </div>

        <p className="mt-10 text-[11px] text-ink-600">
          Runs entirely on this machine · backend on 127.0.0.1:8000
        </p>
      </div>
    </div>
  )
}

function EntryCard({ entry }: { entry: Entry }) {
  const Icon = entry.icon
  const isReady = entry.status === 'ready'
  const outOfScope = entry.status === 'out-of-scope'
  const badge = outOfScope ? 'out of scope' : 'soon'
  const body = (
    <>
      <div className="flex items-start justify-between">
        <span
          className={`grid h-9 w-9 place-items-center rounded-lg ${
            isReady ? 'bg-accent-500/15 text-accent-400' : 'bg-ink-800 text-ink-600'
          }`}
        >
          <Icon size={17} strokeWidth={1.8} />
        </span>
        <span className="text-[10px] uppercase tracking-wide text-ink-600">{entry.step}</span>
      </div>
      <div className="mt-3 flex items-center gap-1.5">
        <span className={`text-[13px] font-semibold ${isReady ? 'text-ink-0' : 'text-ink-400'}`}>
          {entry.title}
        </span>
        {isReady ? (
          <ArrowRight
            size={13}
            className="text-ink-600 transition group-hover:translate-x-0.5 group-hover:text-accent-400"
          />
        ) : (
          <span
            className={`rounded px-1.5 py-0.5 text-[9px] uppercase tracking-wide ${
              outOfScope ? 'border border-ink-700 text-ink-500' : 'bg-ink-800 text-ink-600'
            }`}
          >
            {badge}
          </span>
        )}
      </div>
      <p className="mt-1 text-[11px] leading-relaxed text-ink-400">{entry.description}</p>
    </>
  )

  const base =
    'group block rounded-xl border p-4 transition'
  if (!isReady) {
    return (
      <div className={`${base} cursor-default border-ink-850 bg-ink-900/40 opacity-70`} aria-disabled="true">
        {body}
      </div>
    )
  }
  return (
    <Link
      to={entry.path}
      className={`${base} border-ink-800 bg-ink-900 hover:border-accent-500/60 hover:bg-ink-850`}
    >
      {body}
    </Link>
  )
}
