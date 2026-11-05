import { create } from 'zustand'
import {
  api,
  type Job,
  type PageInfo,
  type PageTransform,
  type SizeMode,
  type SizeSpec,
  type WorkspaceInfo,
} from './api'
import { clampCrop, rotatedSize } from './lib/geometry'
import { resolvePageIdFromUrl, setPageIdInUrl } from './lib/router'

export type Toast = { id: number; kind: 'error' | 'info'; message: string }

type Store = {
  info: WorkspaceInfo | null
  currentId: string | null
  dirty: boolean
  saving: boolean
  job: Job | null
  toasts: Toast[]
  genMode: SizeMode
  genSize: SizeSpec
  setInfo: (info: WorkspaceInfo | null, keepSelection?: boolean) => void
  select: (id: string) => void
  patchPage: (id: string, patch: Partial<PageTransform>) => void
  markSaved: () => void
  setSaving: (value: boolean) => void
  setGenMode: (mode: SizeMode) => void
  setGenSize: (size: SizeSpec) => void
  runJob: (starter: () => Promise<Job>) => Promise<Job | null>
  notify: (kind: Toast['kind'], message: string) => void
  dismiss: (id: number) => void
}

function nextTransform(page: PageInfo, patch: Partial<PageTransform>): PageTransform {
  const merged: PageTransform = { ...page.transform, ...patch }
  const frame = rotatedSize(merged.angle, page.width, page.height)
  return { ...merged, crop: clampCrop(merged.crop, frame.w, frame.h) }
}

let toastId = 0

export const useStore = create<Store>((set, get) => ({
  info: null,
  currentId: null,
  dirty: false,
  saving: false,
  job: null,
  toasts: [],
  genMode: 'any',
  genSize: { w: 0, h: 0 },

  setGenMode: (mode) => set({ genMode: mode }),
  setGenSize: (size) => set({ genSize: size }),

  setInfo: (info, keepSelection = false) => {
    const state = get()
    const previous = keepSelection && state.currentId ? state.currentId : null
    const keep = previous && info?.pages.some((page) => page.id === previous)
    const currentId = keep ? previous : resolvePageIdFromUrl(info?.pages ?? [])
    set({ info, currentId, dirty: false })
    setPageIdInUrl(currentId)
  },

  select: (id) => {
    set({ currentId: id })
    setPageIdInUrl(id)
  },

  patchPage: (id, patch) =>
    set((state) => {
      if (!state.info) return state
      const pages = state.info.pages.map((page) =>
        page.id === id ? { ...page, transform: nextTransform(page, patch) } : page,
      )
      return { info: { ...state.info, pages }, dirty: true }
    }),


  markSaved: () => set({ dirty: false, saving: false }),
  setSaving: (value) => set({ saving: value }),

  runJob: async (starter) => {
    let started: Job
    try {
      started = await starter()
    } catch (error) {
      get().notify('error', (error as Error).message)
      return null
    }
    set({ job: started })

    const finished = await new Promise<Job>((resolve) => {
      const timer = window.setInterval(async () => {
        try {
          const latest = await api.job(started.id)
          set({ job: latest })
          if (latest.status === 'done' || latest.status === 'error') {
            window.clearInterval(timer)
            resolve(latest)
          }
        } catch {
          window.clearInterval(timer)
          resolve(started)
        }
      }, 350)
    })

    if (finished.status === 'error') {
      get().notify('error', finished.errors[0] ?? 'job failed')
    }
    window.setTimeout(() => {
      if (useStore.getState().job?.id === finished.id) set({ job: null })
    }, 3200)
    return finished
  },

  notify: (kind, message) =>
    set((state) => ({ toasts: [...state.toasts, { id: ++toastId, kind, message }] })),

  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
}))

export function useCurrentPage() {
  return useStore((state) => {
    if (!state.info || !state.currentId) return null
    return state.info.pages.find((page) => page.id === state.currentId) ?? null
  })
}
