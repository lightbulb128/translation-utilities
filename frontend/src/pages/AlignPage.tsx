import { useCallback, useEffect, useState } from 'react'
import { api, type PageTransform, type SizePolicy } from '../api'
import { CanvasEditor } from '../components/CanvasEditor'
import { ConfirmOverwrite } from '../components/ConfirmOverwrite'
import { Filmstrip } from '../components/Filmstrip'
import { Inspector } from '../components/Inspector'
import { Landing } from '../components/Landing'
import { Toasts } from '../components/Toasts'
import { TopBar } from '../components/TopBar'
import { clampCrop, recenterCrop, rotatedSize, roundAngle } from '../lib/geometry'
import { useCurrentPage, useStore } from '../store'

const AUTOSAVE_DELAY = 700

export function AlignPage() {
  const info = useStore((state) => state.info)
  const currentId = useStore((state) => state.currentId)
  const job = useStore((state) => state.job)
  const dirty = useStore((state) => state.dirty)
  const saving = useStore((state) => state.saving)
  const setInfo = useStore((state) => state.setInfo)
  const select = useStore((state) => state.select)
  const patchPage = useStore((state) => state.patchPage)
  const runJob = useStore((state) => state.runJob)
  const notify = useStore((state) => state.notify)
  const markSaved = useStore((state) => state.markSaved)
  const setSaving = useStore((state) => state.setSaving)

  const page = useCurrentPage()
  const genMode = useStore((state) => state.genMode)
  const genSize = useStore((state) => state.genSize)
  const setGenMode = useStore((state) => state.setGenMode)
  const setGenSize = useStore((state) => state.setGenSize)
  const [booting, setBooting] = useState(true)
  const [opening, setOpening] = useState(false)
  const [confirm, setConfirm] = useState<{
    pageIds: string[]
    dir: string
    existing: number
    total: number
    samples: string[]
  } | null>(null)

  const index = info && currentId ? info.pages.findIndex((item) => item.id === currentId) : -1
  const busy = opening || Boolean(job && (job.status === 'running' || job.status === 'queued'))

  useEffect(() => {
    let alive = true
    api
      .workspace()
      .then((workspace) => {
        if (alive) setInfo(workspace)
      })
      .catch(() => {
        /* nothing open yet */
      })
      .finally(() => {
        if (alive) setBooting(false)
      })
    return () => {
      alive = false
    }
  }, [setInfo])

  useEffect(() => {
    if (!dirty || !info) return
    const timer = window.setTimeout(async () => {
      setSaving(true)
      try {
        const payload: Record<string, PageTransform> = {}
        for (const item of info.pages) payload[item.id] = item.transform
        await api.savePages(payload)
        markSaved()
      } catch (error) {
        notify('error', (error as Error).message)
        setSaving(false)
      }
    }, AUTOSAVE_DELAY)
    return () => window.clearTimeout(timer)
  }, [dirty, info, markSaved, notify, setSaving])

  const refresh = useCallback(async () => {
    try {
      const workspace = await api.workspace()
      setInfo(workspace, true)
    } catch (error) {
      notify('error', (error as Error).message)
    }
  }, [notify, setInfo])

  const openPath = useCallback(
    async (path: string) => {
      if (!path.trim()) return
      setOpening(true)
      try {
        const workspace = await api.openWorkspace(path.trim())
        setInfo(workspace)
      } catch (error) {
        notify('error', (error as Error).message)
      } finally {
        setOpening(false)
      }
    },
    [notify, setInfo],
  )

  const pickFolder = useCallback(async () => {
    try {
      const { path } = await api.pickFolder()
      if (path) await openPath(path)
    } catch (error) {
      notify('error', (error as Error).message)
    }
  }, [notify, openPath])

  const detectPage = useCallback(async () => {
    if (!currentId) return
    const { genMode, genSize } = useStore.getState()
    const result = await runJob(() =>
      api.generate({
        scope: 'page',
        pageIds: [currentId],
        sizePolicy: 'individual',
        sizeMode: genMode,
        customSize: genMode === 'custom' ? genSize : null,
      }),
    )
    if (result?.status === 'done') await refresh()
  }, [currentId, refresh, runJob])

  const detectAll = useCallback(
    async (sizePolicy: SizePolicy) => {
      const result = await runJob(() =>
        api.generate({ scope: 'all', pageIds: [], sizePolicy, sizeMode: 'any' }),
      )
      if (result?.status === 'done') {
        await refresh()
        notify('info', result.message || 'alignment generated')
      }
    },
    [notify, refresh, runJob],
  )

  const exportPages = useCallback(
    async (pageIds: string[], overwrite = false) => {
      const result = await runJob(() => api.export(pageIds, overwrite))
      if (result?.status === 'done') notify('info', result.message || 'export finished')
      return result
    },
    [notify, runJob],
  )

  const requestExport = useCallback(
    async (pageIds: string[]) => {
      try {
        const status = await api.outputStatus(pageIds)
        if (status.existing > 0) {
          setConfirm({ pageIds, dir: status.dir, existing: status.existing, total: status.total, samples: status.samples })
          return
        }
      } catch (error) {
        notify('error', (error as Error).message)
        return
      }
      await exportPages(pageIds, false)
    },
    [exportPages, notify],
  )

  const resetPage = useCallback(() => {
    if (!page) return
    patchPage(page.id, {
      angle: 0,
      crop: { x: 0, y: 0, w: page.width, h: page.height },
      scaleX: 1,
      scaleY: 1,
      status: 'raw',
      warning: null,
    })
  }, [page, patchPage])

  const move = useCallback(
    (delta: number) => {
      const state = useStore.getState()
      if (!state.info || !state.currentId) return
      const at = state.info.pages.findIndex((item) => item.id === state.currentId)
      const next = state.info.pages[at + delta]
      if (next) select(next.id)
    },
    [select],
  )

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
      if (event.ctrlKey || event.metaKey) {
        if (event.key.toLowerCase() === 'e') {
          event.preventDefault()
          const state = useStore.getState()
          if (state.info) void requestExport(state.info.pages.map((item) => item.id))
        }
        return
      }

      const state = useStore.getState()
      const active = state.info?.pages.find((item) => item.id === state.currentId)
      if (!active) return

      const key = event.key.toLowerCase()
      if (key === 'q') {
        event.preventDefault()
        move(-1)
        return
      }
      if (key === 'e') {
        event.preventDefault()
        move(1)
        return
      }

      // Fine rotation: 0.01 degrees, 0.001 with Shift.
      const angleStep = event.shiftKey ? 0.001 : 0.01
      if (event.key === '[' || event.key === ']') {
        event.preventDefault()
        const delta = event.key === '[' ? -angleStep : angleStep
        const nextAngle = roundAngle(active.transform.angle + delta)
        const crop = recenterCrop(
          active.transform.crop,
          active.transform.angle,
          nextAngle,
          active.width,
          active.height,
        )
        state.patchPage(active.id, { angle: nextAngle, crop })
        return
      }

      // Arrows nudge the crop box by 1 px (10 px with Shift).
      if (event.key.startsWith('Arrow')) {
        event.preventDefault()
        const step = event.shiftKey ? 10 : 1
        const frame = rotatedSize(active.transform.angle, active.width, active.height)
        const crop = { ...active.transform.crop }
        if (event.key === 'ArrowLeft') crop.x -= step
        if (event.key === 'ArrowRight') crop.x += step
        if (event.key === 'ArrowUp') crop.y -= step
        if (event.key === 'ArrowDown') crop.y += step
        state.patchPage(active.id, { crop: clampCrop(crop, frame.w, frame.h) })
        return
      }

      if (event.key.toLowerCase() === 'g') {
        event.preventDefault()
        void detectPage()
      }
    }

    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [detectPage, requestExport, move])

  if (booting) {
    return <div className="grid h-full place-items-center bg-ink-950 text-[12px] text-ink-600">connecting…</div>
  }

  if (!info || !page) {
    return (
      <div className="h-full">
        <Landing busy={opening} onPickFolder={pickFolder} onOpenPath={openPath} />
        <Toasts />
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col bg-ink-950">
      <TopBar
        info={info}
        index={Math.max(index, 0)}
        total={info.pages.length}
        saving={saving}
        busy={busy}
        job={job}
        onOpenFolder={pickFolder}
        onPrev={() => move(-1)}
        onNext={() => move(1)}
        onExportAll={() => requestExport(info.pages.map((item) => item.id))}
      />

      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1">
            <CanvasEditor
              page={page}
              onChange={(patch) => patchPage(page.id, patch)}
            />
          </div>
          <Filmstrip pages={info.pages} currentId={currentId} onSelect={select} />
        </div>
        <Inspector
          page={page}
          index={Math.max(index, 0)}
          total={info.pages.length}
          busy={busy}
          genMode={genMode}
          genSize={genSize}
          onChange={(patch) => patchPage(page.id, patch)}
          onGenModeChange={setGenMode}
          onGenSizeChange={setGenSize}
          onDetectPage={detectPage}
          onDetectAll={detectAll}
          onExportPage={() => requestExport([page.id])}
          onReset={resetPage}
        />
      </div>

      {confirm ? (
        <ConfirmOverwrite
          dir={confirm.dir}
          existing={confirm.existing}
          total={confirm.total}
          samples={confirm.samples}
          busy={busy}
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            const ids = confirm.pageIds
            setConfirm(null)
            void exportPages(ids, true)
          }}
        />
      ) : null}

      <Toasts />
    </div>
  )
}
