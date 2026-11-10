import { useEffect, useRef } from 'react'
import { api, type PageInfo } from '../api'
import { useHorizontalWheelScroll } from '../hooks/useHorizontalWheelScroll'

type Props = {
  pages: PageInfo[]
  currentId: string | null
  onSelect: (id: string) => void
}

export function Filmstrip({ pages, currentId, onSelect }: Props) {
  const currentRef = useRef<HTMLButtonElement>(null)
  const scrollRef = useHorizontalWheelScroll<HTMLDivElement>()

  useEffect(() => {
    currentRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' })
  }, [currentId])

  return (
    <div ref={scrollRef} className="scroll-thin flex h-[118px] shrink-0 items-stretch gap-2 overflow-x-auto border-t border-ink-800 bg-ink-900 px-3 py-2">
      {pages.map((page, index) => {
        const active = page.id === currentId
        const warning = Boolean(page.transform.warning)
        const done = page.transform.status !== 'raw'
        return (
          <button
            key={page.id}
            ref={active ? currentRef : undefined}
            type="button"
            onClick={() => onSelect(page.id)}
            title={`${page.name}${warning ? ` — ${page.transform.warning}` : ''}`}
            className={`group relative flex w-[62px] shrink-0 flex-col items-center gap-1 rounded-md border p-1 transition ${
              active
                ? 'border-accent-500 bg-ink-800'
                : 'border-transparent hover:border-ink-600 hover:bg-ink-850'
            }`}
          >
            <div className="h-[72px] w-full overflow-hidden rounded bg-ink-850">
              <img
                src={api.previewUrl(page.id, 'thumb', page.sourceVersion)}
                alt={page.name}
                loading="lazy"
                draggable={false}
                className="h-full w-full object-cover"
              />
            </div>
            <span
              className={`text-[10px] font-medium ${active ? 'text-ink-0' : 'text-ink-400 group-hover:text-ink-300'}`}
            >
              {index + 1}
            </span>
            <span
              className={`absolute right-1 top-1 h-1.5 w-1.5 rounded-full ${
                warning ? 'bg-amber-400' : done ? 'bg-emerald-400' : 'bg-ink-600'
              }`}
            />
          </button>
        )
      })}
    </div>
  )
}
