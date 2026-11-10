import { ArrowRight, Crop, Languages, Layers, PackageOpen, Sparkles, UploadCloud } from 'lucide-react'
import type { ComponentType } from 'react'
import { Link } from '../components/Link'
import { ThemeToggle } from '../components/ThemeToggle'

type Entry = {
  path: string
  title: string
  description: string
  icon: ComponentType<{ size?: number; strokeWidth?: number; className?: string }>
}

const ENTRIES: Entry[] = [
  {
    path: '/align',
    title: 'Align & Crop',
    description: 'Rotate, crop and stretch raw scans into clean page images.',
    icon: Crop,
  },
  {
    path: '/translate',
    title: 'Translate',
    description: 'Mark text regions, annotate Japanese dialogue and enter translations.',
    icon: Languages,
  },
  {
    path: '/embed',
    title: 'Embed',
    description: 'Wipe background text with patches, typeset the translation, export layered PSDs.',
    icon: Layers,
  },
  {
    path: '/embed3',
    title: 'Embed v3',
    description:
      'Selection-based cleanup and cached multi-font text layers, exported as flattened PNG pages.',
    icon: Sparkles,
  },
  {
    path: '/organize',
    title: 'Organize',
    description: 'Check grayscale, compress, split censored pages and merge batches for upload.',
    icon: PackageOpen,
  },
  {
    path: '/upload',
    title: 'Upload',
    description:
      'Send finished pages to Bilibili, Xiaohongshu or E-Hentai, with optional draft creation.',
    icon: UploadCloud,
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

        <div className="mt-10 flex flex-col gap-3">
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
      </div>
    </Link>
  )
}
