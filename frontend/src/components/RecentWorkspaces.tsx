import { useEffect, useState } from 'react'
import { api } from '../api'

type Props = { busy: boolean; onSelect: (path: string) => void }

export function RecentWorkspaces({ busy, onSelect }: Props) {
  const [roots, setRoots] = useState<string[]>([])

  useEffect(() => {
    void api.recentWorkspaces().then(setRoots).catch(() => setRoots([]))
  }, [])

  if (!roots.length) return null
  return (
    <div className="mt-4 border-t border-ink-800 pt-3">
      <h3 className="mb-2 text-[11px] font-medium text-ink-400">Recent workspaces</h3>
      <div className="flex flex-col gap-1">
        {roots.map((root) => (
          <button key={root} type="button" disabled={busy} onClick={() => onSelect(root)}
            className="truncate rounded px-2 py-1 text-left font-mono text-[11px] text-ink-300 hover:bg-ink-850 disabled:opacity-40">
            {root}
          </button>
        ))}
      </div>
    </div>
  )
}
