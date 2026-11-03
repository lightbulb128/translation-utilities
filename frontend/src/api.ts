export type Crop = { x: number; y: number; w: number; h: number }

export type PageTransform = {
  angle: number
  crop: Crop
  scaleX: number
  scaleY: number
  status: 'raw' | 'generated' | 'adjusted' | 'reviewed'
  warning: string | null
}

export type PageInfo = {
  id: string
  name: string
  width: number
  height: number
  dpi: number | null
  mode: string
  transform: PageTransform
}

export type Settings = {
  scanDir: string
  outDir: string
}

export type WorkspaceInfo = {
  root: string
  scanDir: string
  outDir: string
  pages: PageInfo[]
  settings: Settings
}

export type Job = {
  id: string
  kind: string
  status: 'queued' | 'running' | 'done' | 'error'
  total: number
  done: number
  current: string | null
  message: string
  errors: string[]
  result: Record<string, unknown> | null
  updated: number
}

export type SizePolicy = 'individual' | 'interior' | 'uniform'
export type SizeMode = 'any' | 'previous' | 'next' | 'custom'
export type SizeSpec = { w: number; h: number }

const JSON_HEADERS = { 'Content-Type': 'application/json' }

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { headers: JSON_HEADERS, ...init })
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = (await response.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
      else if (body.detail) detail = JSON.stringify(body.detail)
    } catch {
      /* keep the status text */
    }
    throw new Error(detail)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const api = {
  health: () => request<{ ok: boolean; workspace: string | null }>('/api/health'),

  pickFolder: () => request<{ path: string | null }>('/api/dialog/pick-folder', { method: 'POST' }),

  openWorkspace: (path: string) =>
    request<WorkspaceInfo>('/api/workspace/open', {
      method: 'POST',
      body: JSON.stringify({ path }),
    }),

  workspace: () => request<WorkspaceInfo>('/api/workspace'),

  closeWorkspace: () => request<{ ok: boolean }>('/api/workspace/close', { method: 'POST' }),

  savePages: (pages: Record<string, PageTransform>) =>
    request<{ ok: boolean; saved: number }>('/api/pages', {
      method: 'PUT',
      body: JSON.stringify({ pages }),
    }),

  generate: (options: {
    scope: 'all' | 'page'
    pageIds: string[]
    sizePolicy: SizePolicy
    sizeMode: SizeMode
    customSize?: SizeSpec | null
  }) =>
    request<Job>('/api/align/generate', {
      method: 'POST',
      body: JSON.stringify(options),
    }),

  export: (pageIds: string[], overwrite = false) =>
    request<Job>('/api/align/export', {
      method: 'POST',
      body: JSON.stringify({ pageIds, overwrite }),
    }),

  outputStatus: (pageIds: string[]) =>
    request<{ dir: string; total: number; existing: number; samples: string[] }>(
      `/api/output/status?pageIds=${encodeURIComponent(pageIds.join(','))}`,
    ),

  job: (id: string) => request<Job>(`/api/jobs/${id}`),

  previewUrl: (pageId: string, size: 'thumb' | 'mid' | 'hi') =>
    `/api/pages/${encodeURIComponent(pageId)}/preview?size=${size}`,
}
