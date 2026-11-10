import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  FolderOpen,
  Loader2,
  LogIn,
  RefreshCw,
  Save,
  ShieldCheck,
  Trash2,
  UploadCloud,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  api,
  type UploadAccount,
  type UploadCredentialStatus,
  type UploadFolder,
  type UploadImageList,
  type UploadPlatform,
  type UploadResult,
} from '../api'
import { JobBar } from '../components/JobBar'
import { Link } from '../components/Link'
import { ThemeToggle } from '../components/ThemeToggle'
import { Toasts } from '../components/Toasts'
import { UploadLanding } from '../components/UploadLanding'
import { useStore } from '../store'

const primary =
  'flex items-center gap-1.5 rounded-md bg-accent-500 px-3 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40'
const secondary =
  'flex items-center gap-1.5 rounded-md border border-ink-700 px-3 py-1.5 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0 disabled:opacity-40'
const field =
  'rounded-md border border-ink-700 bg-ink-850 px-2 py-1.5 font-mono text-[11px] text-ink-0 outline-none placeholder:text-ink-600 focus:border-accent-500'
const card = 'rounded-xl border border-ink-800 bg-ink-900 p-4'

const EHENTAI_CATEGORIES: [string, string][] = [
  ['doujinshi', 'Doujinshi'],
  ['manga', 'Manga'],
  ['artistcg', 'Artist CG'],
  ['gamecg', 'Game CG'],
  ['imageset', 'Image Set'],
  ['cosplay', 'Cosplay'],
  ['asianporn', 'Asian Porn'],
  ['nonh', 'Non-H'],
  ['western', 'Western'],
  ['misc', 'Misc'],
]

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

async function writeClipboard(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text)
    return
  }
  const area = document.createElement('textarea')
  area.value = text
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  try {
    area.select()
    document.execCommand('copy')
  } finally {
    area.remove()
  }
}

export function UploadPage() {
  const runJob = useStore((state) => state.runJob)
  const notify = useStore((state) => state.notify)
  const job = useStore((state) => state.job)

  const [booting, setBooting] = useState(true)
  const [root, setRoot] = useState<string | null>(null)
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [platforms, setPlatforms] = useState<UploadPlatform[]>([])
  const [platform, setPlatform] = useState('bilibili')
  const [credStatus, setCredStatus] = useState<UploadCredentialStatus | null>(null)
  const [cookie, setCookie] = useState('')
  const [account, setAccount] = useState<UploadAccount | null>(null)
  const [credBusy, setCredBusy] = useState<'save' | 'check' | 'clear' | null>(null)

  const [folders, setFolders] = useState<UploadFolder[]>([])
  const [folder, setFolder] = useState('')
  const [excludeCensored, setExcludeCensored] = useState(true)
  const [listing, setListing] = useState<UploadImageList | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [loadingImages, setLoadingImages] = useState(false)
  const [refreshToken, setRefreshToken] = useState(0)

  const [title, setTitle] = useState('')
  const [category, setCategory] = useState('doujinshi')
  const [createDraft, setCreateDraft] = useState(true)
  const [delayMs, setDelayMs] = useState(1500)
  const [result, setResult] = useState<UploadResult | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  const loadWorkspace = useCallback(async () => {
    setError(null)
    setListing(null)
    setSelected(new Set())
    setLoadingImages(true)
    try {
      const [nextPlatforms, nextFolders] = await Promise.all([
        api.uploadPlatforms(),
        api.uploadFolders(),
      ])
      setPlatforms(nextPlatforms)
      setFolders(nextFolders)
      if (nextFolders.length === 0) setLoadingImages(false)
      setFolder((current) => {
        if (current && nextFolders.some((item) => item.path === current)) return current
        const preferred = nextFolders.find((item) => item.name === 'compressed') ?? nextFolders[0]
        return preferred?.path ?? ''
      })
      setRefreshToken((value) => value + 1)
    } catch (err) {
      setError((err as Error).message)
      setLoadingImages(false)
    }
  }, [])

  const openPath = useCallback(
    async (path: string) => {
      setOpening(true)
      setError(null)
      try {
        const info = await api.openWorkspace(path)
        setRoot(info.root)
        setFolder('')
        setTitle(info.root.split(/[\\/]/).filter(Boolean).pop() ?? '')
        setAccount(null)
        await loadWorkspace()
      } catch (err) {
        setError((err as Error).message)
      } finally {
        setOpening(false)
      }
    },
    [loadWorkspace],
  )

  const pickFolder = useCallback(async () => {
    setOpening(true)
    setError(null)
    try {
      const picked = await api.pickFolder()
      if (picked.path) await openPath(picked.path)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setOpening(false)
    }
  }, [openPath])

  useEffect(() => {
    let alive = true
    void (async () => {
      try {
        const info = await api.workspace()
        if (!alive) return
        setRoot(info.root)
        setTitle(info.root.split(/[\\/]/).filter(Boolean).pop() ?? '')
        await loadWorkspace()
      } catch (err) {
        if (alive && (!(err instanceof Error) || err.message !== 'no workspace is open')) {
          setError((err as Error).message)
        }
        if (alive) setRoot(null)
      } finally {
        if (alive) setBooting(false)
      }
    })()
    return () => {
      alive = false
    }
  }, [loadWorkspace])

  useEffect(() => {
    if (!root || !platform) return
    let alive = true
    api
      .uploadCredentialStatus(platform)
      .then((status) => {
        if (alive) setCredStatus(status)
      })
      .catch(() => {
        if (alive) setCredStatus(null)
      })
    return () => {
      alive = false
    }
  }, [root, platform])

  useEffect(() => {
    if (!root || !folder) return
    let alive = true
    api
      .uploadImages(folder, excludeCensored)
      .then((next) => {
        if (!alive) return
        setListing(next)
        setSelected(
          new Set(next.images.filter((image) => !image.excluded).map((image) => image.name)),
        )
      })
      .catch((err) => {
        if (!alive) return
        setError((err as Error).message)
        setListing(null)
      })
      .finally(() => {
        if (alive) setLoadingImages(false)
      })
    return () => {
      alive = false
    }
  }, [root, folder, excludeCensored, refreshToken])

  const selectedImages = useMemo(
    () => (listing?.images ?? []).filter((image) => !image.excluded && selected.has(image.name)),
    [listing, selected],
  )
  const selectedBytes = selectedImages.reduce((sum, image) => sum + image.bytes, 0)
  const oversized = selectedImages.filter((image) => {
    const lower = image.name.toLowerCase()
    const limitMb =
      platform === 'ehentai'
        ? lower.endsWith('.png')
          ? 50
          : lower.endsWith('.gif')
            ? 10
            : 20
        : 20
    return image.bytes > limitMb * 1024 * 1024
  }).length
  const jobRunning = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  const activePlatform = platforms.find((item) => item.id === platform)
  const ready = Boolean(activePlatform?.ready)
  const browserMode = activePlatform?.mode === 'browser'
  const maxImages = activePlatform?.maxImages ?? null
  const maxImagesUnit = activePlatform?.maxImagesUnit ?? 'upload'
  const tooMany = maxImages !== null && selectedImages.length > maxImages
  const configured = browserMode || Boolean(credStatus?.configured && credStatus.missing.length === 0)
  const resultPlatform = result
    ? (platforms.find((item) => item.id === result.platform) ?? activePlatform)
    : activePlatform

  const changePlatform = (id: string) => {
    if (id === platform) return
    const next = platforms.find((item) => item.id === id)
    setPlatform(id)
    setCookie('')
    setAccount(null)
    setResult(null)
    if (next?.mode === 'browser' && next.preferredFolder) {
      const preferred = folders.find(
        (item) =>
          item.name === next.preferredFolder ||
          item.path.endsWith(`/${next.preferredFolder}`),
      )
      if (preferred) {
        setListing(null)
        setSelected(new Set())
        setLoadingImages(true)
        setFolder(preferred.path)
      }
    }
  }

  const saveCredentials = async () => {
    if (!cookie.trim()) return
    setCredBusy('save')
    try {
      const status = await api.saveUploadCredentials(platform, cookie.trim())
      setCredStatus(status)
      setCookie('')
      notify('info', 'Credentials saved')
    } catch (err) {
      notify('error', (err as Error).message)
    } finally {
      setCredBusy(null)
    }
  }

  const checkLogin = async () => {
    setCredBusy('check')
    try {
      const next = await api.checkUploadAccount(platform)
      setAccount(next)
      if (next.loggedIn) {
        notify(
          'info',
          next.username || next.userId
            ? `Logged in as ${next.username ?? next.userId}`
            : 'Logged in',
        )
      }
    } catch (err) {
      notify('error', (err as Error).message)
    } finally {
      setCredBusy(null)
    }
  }

  const clearCredentials = async () => {
    setCredBusy('clear')
    try {
      setCredStatus(await api.clearUploadCredentials(platform))
      setAccount(null)
    } catch (err) {
      notify('error', (err as Error).message)
    } finally {
      setCredBusy(null)
    }
  }

  const closeBrowser = async () => {
    setCredBusy('clear')
    try {
      await api.closeUploadBrowser(platform)
      setAccount(null)
      notify('info', 'Browser closed')
    } catch (err) {
      notify('error', (err as Error).message)
    } finally {
      setCredBusy(null)
    }
  }

  const runUpload = async () => {
    if (!listing || selectedImages.length === 0) return
    setResult(null)
    setError(null)
    const finished = await runJob(() =>
      api.startUpload({
        platform,
        folder: listing.folder,
        names: selectedImages.map((image) => image.name),
        excludeCensored,
        delayMs,
        createDraft,
        title: title.trim() || null,
        category: platform === 'ehentai' ? category : null,
        cover: null,
      }),
    )
    if (finished?.result) setResult(finished.result as unknown as UploadResult)
  }

  const copy = useCallback(
    async (text: string, key: string) => {
      try {
        await writeClipboard(text)
        setCopied(key)
        window.setTimeout(() => setCopied((current) => (current === key ? null : current)), 1500)
      } catch {
        notify('error', 'Clipboard is unavailable')
      }
    },
    [notify],
  )

  const toggle = (name: string) =>
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })

  if (booting) {
    return (
      <div className="grid h-full place-items-center bg-ink-950 text-[12px] text-ink-600">
        connecting…
      </div>
    )
  }

  if (!root) {
    return (
      <div className="h-full">
        <UploadLanding
          busy={opening}
          error={error}
          onPickFolder={() => void pickFolder()}
          onOpenPath={(path) => void openPath(path)}
        />
        <Toasts />
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col bg-ink-950">
      <header className="shrink-0 border-b border-ink-800 bg-ink-900">
        <div className="flex h-13 items-center gap-3 px-3">
          <Link
            to="/"
            title="Back to the index"
            ariaLabel="Back to the index"
            className="grid h-7 w-7 place-items-center rounded text-ink-400 transition hover:bg-ink-800 hover:text-ink-0"
          >
            <ArrowLeft size={14} />
          </Link>
          <div className="flex items-center gap-2">
            <div className="grid h-7 w-7 place-items-center rounded bg-accent-500/15 text-accent-400">
              <span className="text-[13px] font-black">M</span>
            </div>
            <div className="leading-tight">
              <div className="text-[13px] font-semibold text-ink-0">Manga Translation</div>
              <div className="text-[10px] uppercase tracking-wide text-ink-400">Upload</div>
            </div>
          </div>
          <div className="mx-2 h-6 w-px bg-ink-800" />
          <button
            type="button"
            onClick={() => void pickFolder()}
            title={root}
            className="flex min-w-0 items-center gap-2 rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
          >
            <FolderOpen size={13} className="shrink-0" />
            <span className="max-w-[360px] truncate font-mono">{root}</span>
          </button>
          <div className="ml-auto flex items-center gap-1">
            <button
              type="button"
              onClick={() => void loadWorkspace()}
              disabled={jobRunning || opening}
              title="Re-scan final/"
              className="grid h-7 w-7 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0 disabled:opacity-30"
            >
              <RefreshCw size={14} />
            </button>
            <ThemeToggle />
          </div>
        </div>
        <JobBar job={job} keepResult />
      </header>

      {error ? (
        <div className="flex items-start gap-2 border-b border-red-500/30 bg-red-500/10 px-3 py-1.5 text-[11px] text-red-300 light:text-red-700">
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[1080px] flex-col gap-4 px-6 py-6">
          <div className="flex flex-wrap items-center gap-3">
            <div className="min-w-0 flex-1">
              <h1 className="text-sm font-semibold text-ink-0">Upload final pages</h1>
              <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                Choose a folder under <code className="font-mono">final/</code>, select pages, upload
                them and optionally create a platform draft with the images already inserted.
              </p>
            </div>
          </div>

          {folders.length === 0 ? (
            <div className={card}>
              <p className="text-[12px] text-ink-300">
                No images were found under <code className="font-mono">final/</code>.
              </p>
              <Link
                to="/organize"
                className="mt-2 inline-block rounded-md border border-ink-700 px-3 py-1.5 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
              >
                Run Organize first
              </Link>
            </div>
          ) : null}

          <section className={card}>
            <h2 className="text-[12px] font-semibold text-ink-0">Platform</h2>
            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
              {platforms.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  disabled={!item.ready}
                  onClick={() => changePlatform(item.id)}
                  className={`rounded-lg border p-3 text-left transition ${
                    item.id === platform
                      ? 'border-accent-500 bg-accent-500/10'
                      : 'border-ink-800 bg-ink-950/40'
                  } ${item.ready ? 'hover:border-ink-600' : 'cursor-not-allowed opacity-50'}`}
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[12px] font-semibold text-ink-0">{item.name}</span>
                    {!item.ready ? (
                      <span className="rounded bg-ink-800 px-1.5 py-0.5 text-[9px] uppercase tracking-wide text-ink-500">
                        soon
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-[10px] leading-relaxed text-ink-500">
                    {item.description}
                  </p>
                </button>
              ))}
            </div>
          </section>

          {browserMode ? (
            <section className={card}>
              <div className="flex flex-wrap items-center gap-2">
                <ShieldCheck size={14} className="text-accent-400" />
                <h2 className="text-[12px] font-semibold text-ink-0">
                  {activePlatform?.name ?? platform} browser session
                </h2>
                <span
                  className={`rounded px-1.5 py-0.5 text-[9px] uppercase tracking-wide ${
                    account?.loggedIn
                      ? 'bg-emerald-500/15 text-emerald-400'
                      : 'bg-ink-800 text-ink-500'
                  }`}
                >
                  {account
                    ? account.loggedIn
                      ? 'logged in'
                      : 'not logged in'
                    : 'not checked'}
                </span>
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                {activePlatform?.hint}
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void checkLogin()}
                  disabled={credBusy !== null || jobRunning}
                  className={primary}
                >
                  {credBusy === 'check' ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <LogIn size={13} />
                  )}
                  Open browser & check login
                </button>
                <button
                  type="button"
                  onClick={() => void closeBrowser()}
                  disabled={credBusy !== null || jobRunning}
                  className={secondary}
                >
                  <Trash2 size={13} />
                  Close browser
                </button>
              </div>
              {account ? (
                <p
                  className={`mt-2 text-[11px] ${
                    account.loggedIn ? 'text-emerald-400' : 'text-amber-400'
                  }`}
                >
                  {account.loggedIn
                    ? `Logged in${account.username ? ` as ${account.username}` : ''}`
                    : account.message || 'Not logged in'}
                </p>
              ) : null}
              {platform === 'ehentai' ? (
                <details className="mt-3 rounded-lg border border-ink-800 bg-ink-950/40 p-3">
                  <summary className="cursor-pointer text-[10px] uppercase tracking-wide text-ink-500">
                    Cookie fallback (robot check)
                  </summary>
                  <p className="mt-2 text-[10px] leading-relaxed text-ink-500">
                    Paste the Cookie header from a logged-in e-hentai.org tab. It is stored
                    in <code className="font-mono">.state/upload/ehentai.json</code> and
                    injected into the handoff browser before the upload page opens. Clear
                    removes that file; it does not log out the handoff browser profile.
                  </p>
                  <textarea
                    value={cookie}
                    onChange={(event) => setCookie(event.target.value)}
                    rows={3}
                    spellCheck={false}
                    placeholder="ipb_member_id=...; ipb_pass_hash=...; ..."
                    className={`${field} mt-2 w-full resize-y`}
                  />
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => void saveCredentials()}
                      disabled={!cookie.trim() || credBusy !== null}
                      className={primary}
                    >
                      {credBusy === 'save' ? (
                        <Loader2 size={13} className="animate-spin" />
                      ) : (
                        <Save size={13} />
                      )}
                      Save cookies
                    </button>
                    <button
                      type="button"
                      onClick={() => void clearCredentials()}
                      disabled={!credStatus?.configured || credBusy !== null}
                      className={secondary}
                    >
                      <Trash2 size={13} />
                      Clear
                    </button>
                  </div>
                  {credStatus?.configured ? (
                    <p className="mt-2 text-[10px] text-ink-500">
                      Stored cookies: {credStatus.cookieNames.join(', ')}
                    </p>
                  ) : null}
                </details>
              ) : null}
              <p className="mt-2 text-[10px] leading-relaxed text-ink-600">
                The first run opens Chrome. Log in once; the profile is stored in{' '}
                <code className="font-mono">.state/browsers/{platform}</code> and reused next
                time.
                {activePlatform?.handoffHint ? ` ${activePlatform.handoffHint}` : ''}
              </p>
            </section>
          ) : (
            <section className={card}>
              <div className="flex flex-wrap items-center gap-2">
                <ShieldCheck size={14} className="text-accent-400" />
                <h2 className="text-[12px] font-semibold text-ink-0">
                  {activePlatform?.name ?? platform} credentials
                </h2>
                <span
                  className={`rounded px-1.5 py-0.5 text-[9px] uppercase tracking-wide ${
                    configured
                      ? 'bg-emerald-500/15 text-emerald-400'
                      : credStatus?.configured
                        ? 'bg-amber-500/15 text-amber-400'
                        : 'bg-ink-800 text-ink-500'
                  }`}
                >
                  {configured ? 'ready' : credStatus?.configured ? 'incomplete' : 'not configured'}
                </span>
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                {activePlatform?.hint}
              </p>
              <textarea
                value={cookie}
                onChange={(event) => setCookie(event.target.value)}
                rows={3}
                spellCheck={false}
                placeholder="SESSDATA=...; bili_jct=...; buvid3=..."
                className={`${field} mt-3 w-full resize-y`}
              />
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void saveCredentials()}
                  disabled={!cookie.trim() || credBusy !== null}
                  className={primary}
                >
                  {credBusy === 'save' ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <Save size={13} />
                  )}
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => void checkLogin()}
                  disabled={!credStatus?.configured || credBusy !== null}
                  className={secondary}
                >
                  {credBusy === 'check' ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <LogIn size={13} />
                  )}
                  Test login
                </button>
                <button
                  type="button"
                  onClick={() => void clearCredentials()}
                  disabled={!credStatus?.configured || credBusy !== null}
                  className={secondary}
                >
                  <Trash2 size={13} />
                  Clear
                </button>
              </div>
              {credStatus?.configured ? (
                <p className="mt-2 text-[10px] text-ink-500">
                  Stored cookies: {credStatus.cookieNames.join(', ')}
                  {credStatus.missing.length
                    ? ` · missing ${credStatus.missing.join(', ')}`
                    : ''}
                </p>
              ) : null}
              {account ? (
                <p
                  className={`mt-1 text-[11px] ${
                    account.loggedIn ? 'text-emerald-400' : 'text-amber-400'
                  }`}
                >
                  {account.loggedIn
                    ? `Logged in as ${account.username ?? account.userId}`
                    : account.message || 'Not logged in'}
                </p>
              ) : null}
              <p className="mt-2 text-[10px] leading-relaxed text-ink-600">
                DevTools → Network → any api.bilibili.com request → Request Headers → Cookie. The
                value is stored in <code className="font-mono">.state/upload/</code> on this
                machine and is never returned by the API.
              </p>
            </section>
          )}

          <section className={card}>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[12px] font-semibold text-ink-0">Pages</h2>
              <select
                value={folder}
                onChange={(event) => {
                  setListing(null)
                  setSelected(new Set())
                  setLoadingImages(true)
                  setFolder(event.target.value)
                }}
                className="rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-0 outline-none focus:border-accent-500"
              >
                {folders.map((item) => (
                  <option key={item.path} value={item.path}>
                    {item.path} · {item.count} files · {formatBytes(item.bytes)}
                  </option>
                ))}
              </select>
              <label className="flex items-center gap-1.5 text-[11px] text-ink-300">
                <input
                  type="checkbox"
                  checked={excludeCensored}
                  onChange={(event) => {
                    setLoadingImages(true)
                    setExcludeCensored(event.target.checked)
                  }}
                />
                Exclude censored variants (*c, *cen, *censor, *censored)
              </label>
              <div className="ml-auto flex items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    setSelected(
                      new Set(
                        (listing?.images ?? [])
                          .filter((image) => !image.excluded)
                          .map((image) => image.name),
                      ),
                    )
                  }
                  className={secondary}
                >
                  Select all
                </button>
                <button type="button" onClick={() => setSelected(new Set())} className={secondary}>
                  Select none
                </button>
                <span className="text-[10px] text-ink-500">
                  {selectedImages.length} selected · {formatBytes(selectedBytes)}
                </span>
              </div>
            </div>

            {loadingImages ? (
              <div className="mt-4 flex items-center gap-2 text-[11px] text-ink-500">
                <Loader2 size={13} className="animate-spin" />
                loading pages…
              </div>
            ) : listing ? (
              <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(84px,1fr))] gap-2">
                {listing.images.map((image) => {
                  const checked = selected.has(image.name)
                  return (
                    <label
                      key={image.name}
                      className={`group cursor-pointer rounded-lg border p-1 transition ${
                        image.excluded
                          ? 'cursor-not-allowed border-ink-800 opacity-40'
                          : checked
                            ? 'border-accent-500 bg-accent-500/10'
                            : 'border-ink-800 bg-ink-950/40 hover:border-ink-600'
                      }`}
                    >
                      <input
                        type="checkbox"
                        className="sr-only"
                        checked={checked}
                        disabled={image.excluded}
                        onChange={() => toggle(image.name)}
                      />
                      <div className="relative aspect-[3/4] overflow-hidden rounded bg-ink-850">
                        <img
                          src={api.uploadImageUrl(image.path, 320, image.version)}
                          alt={image.name}
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                        {image.excluded ? (
                          <span className="absolute inset-x-0 bottom-0 bg-rose-500/85 px-1 py-0.5 text-center text-[9px] text-white">
                            censored
                          </span>
                        ) : checked ? (
                          <span className="absolute right-1 top-1 grid h-4 w-4 place-items-center rounded-full bg-accent-500 text-on-accent">
                            <Check size={10} />
                          </span>
                        ) : null}
                      </div>
                      <div className="mt-1 truncate px-0.5 font-mono text-[9px] text-ink-400">
                        {image.name}
                      </div>
                      <div className="px-0.5 text-[9px] text-ink-600">
                        {formatBytes(image.bytes)}
                      </div>
                    </label>
                  )
                })}
              </div>
            ) : null}
            {listing && listing.excludedCount > 0 ? (
              <p className="mt-2 text-[10px] text-ink-600">
                {listing.excludedCount} censored variant(s) excluded from selection.
              </p>
            ) : null}
            {oversized > 0 ? (
              <p className="mt-1 text-[10px] text-amber-400">
                {platform === 'ehentai'
                  ? `${oversized} selected file(s) exceed E-Hentai's per-file limit (JPG/WebP 20 MB, PNG 50 MB, GIF 10 MB).`
                  : `${oversized} selected file(s) are over 20 MB; some platforms may reject or re-encode them. final/compressed is safer.`}
              </p>
            ) : null}
          </section>

          {browserMode ? (
            <section className={card}>
              <div className="flex flex-wrap items-end gap-3">
                <div className="min-w-[240px] flex-1">
                  <h2 className="text-[12px] font-semibold text-ink-0">
                    Upload into the browser
                  </h2>
                  <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                    A Chrome window opens on {activePlatform?.name ?? 'the platform'}. The
                    images are uploaded for you.
                    {activePlatform?.handoffHint ? ` ${activePlatform.handoffHint}` : ''}
                  </p>
                </div>
                {platform === 'ehentai' ? (
                  <>
                    <label className="min-w-[220px] flex-1">
                      <span className="text-[10px] uppercase tracking-wide text-ink-500">
                        Gallery title
                      </span>
                      <input
                        value={title}
                        onChange={(event) => setTitle(event.target.value)}
                        maxLength={200}
                        placeholder="Title for the new gallery"
                        className={`${field} mt-1 w-full`}
                      />
                    </label>
                    <label className="w-40">
                      <span className="text-[10px] uppercase tracking-wide text-ink-500">
                        Category
                      </span>
                      <select
                        value={category}
                        onChange={(event) => setCategory(event.target.value)}
                        className={`${field} mt-1 w-full`}
                      >
                        {EHENTAI_CATEGORIES.map(([value, label]) => (
                          <option key={value} value={value}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </label>
                  </>
                ) : null}
                <button
                  type="button"
                  onClick={() => void runUpload()}
                  disabled={
                    !ready ||
                    selectedImages.length === 0 ||
                    jobRunning ||
                    tooMany ||
                    (platform === 'ehentai' && !title.trim())
                  }
                  className={`${primary} pb-2`}
                >
                  {jobRunning ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <UploadCloud size={13} />
                  )}
                  Upload {selectedImages.length} image(s) to browser
                </button>
              </div>
              {maxImages ? (
                <p className={`mt-2 text-[10px] ${tooMany ? 'text-amber-400' : 'text-ink-600'}`}>
                  {tooMany
                    ? `This platform supports at most ${maxImages} images per ${maxImagesUnit}. Select fewer${
                        platform === 'xiaohongshu' ? ' or use final/merged' : ''
                      }.`
                    : `Maximum ${maxImages} images per ${maxImagesUnit}.`}
                </p>
              ) : null}
              {platform === 'ehentai' && !title.trim() ? (
                <p className="mt-2 text-[10px] text-amber-400">
                  Enter a gallery title; E-Hentai requires one to create the gallery.
                </p>
              ) : null}
            </section>
          ) : (
            <section className={card}>
              <div className="flex flex-wrap items-end gap-3">
                <label className="min-w-[240px] flex-1">
                  <span className="text-[10px] uppercase tracking-wide text-ink-500">
                    Draft title
                  </span>
                  <input
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    maxLength={40}
                    placeholder="Title for the draft column"
                    className={`${field} mt-1 w-full`}
                  />
                </label>
                <label className="flex items-center gap-1.5 pb-2 text-[11px] text-ink-300">
                  <input
                    type="checkbox"
                    checked={createDraft}
                    onChange={(event) => setCreateDraft(event.target.checked)}
                  />
                  Create a draft column with these images
                </label>
                <label className="flex items-center gap-1.5 pb-2 text-[11px] text-ink-300">
                  Pause
                  <input
                    type="number"
                    min={0}
                    max={30000}
                    step={250}
                    value={delayMs}
                    onChange={(event) => setDelayMs(Number(event.target.value) || 0)}
                    className={`${field} w-20 text-center`}
                  />
                  ms
                </label>
                <button
                  type="button"
                  onClick={() => void runUpload()}
                  disabled={
                    !ready ||
                    !configured ||
                    selectedImages.length === 0 ||
                    jobRunning ||
                    tooMany
                  }
                  className={`${primary} pb-2`}
                >
                  {jobRunning ? (
                    <Loader2 size={13} className="animate-spin" />
                  ) : (
                    <UploadCloud size={13} />
                  )}
                  Upload {selectedImages.length} image(s)
                </button>
              </div>
              {!ready ? (
                <p className="mt-2 text-[10px] text-ink-600">
                  This platform is not implemented yet.
                </p>
              ) : !configured ? (
                <p className="mt-2 text-[10px] text-ink-600">Save a valid cookie first.</p>
              ) : null}
            </section>
          )}

          {result ? (
            result.mode === 'browser' || result.browserOpen ? (
              <section className={card}>
                <div className="flex flex-wrap items-center gap-2">
                  <CheckCircle2 size={14} className="text-emerald-400" />
                  <h2 className="text-[12px] font-semibold text-ink-0">
                    Uploaded to the browser
                  </h2>
                  <span className="text-[11px] text-ink-400">{result.message}</span>
                </div>
                {result.handoffUrl ? (
                  <p className="mt-3 text-[11px] text-ink-300">
                    The Chrome window is open on the handoff page:{' '}
                    <code className="font-mono text-[10px] text-ink-400">{result.handoffUrl}</code>
                  </p>
                ) : null}
                <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                  {resultPlatform?.handoffHint ?? 'Finish the upload in that window.'}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void closeBrowser()}
                    disabled={credBusy !== null}
                    className={secondary}
                  >
                    <Trash2 size={12} />
                    Close browser
                  </button>
                </div>
                {result.fatal ? (
                  <p className="mt-2 flex items-center gap-1.5 text-[11px] text-red-300 light:text-red-700">
                    <AlertTriangle size={12} />
                    The browser handoff stopped before the images were uploaded.
                  </p>
                ) : null}
                {result.failed.length ? (
                  <div className="mt-3 rounded-lg border border-red-500/30 bg-red-500/5 p-2">
                    {result.failed.map((failure) => (
                      <p
                        key={failure.name}
                        className="text-[10px] text-red-300 light:text-red-700"
                      >
                        <span className="font-mono">{failure.name}</span>: {failure.error}
                      </p>
                    ))}
                  </div>
                ) : null}
              </section>
            ) : (
              <section className={card}>
                <div className="flex flex-wrap items-center gap-2">
                  <CheckCircle2 size={14} className="text-emerald-400" />
                  <h2 className="text-[12px] font-semibold text-ink-0">Results</h2>
                  <span className="text-[11px] text-ink-400">{result.message}</span>
                  <div className="ml-auto flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => void copy(result.html, 'html')}
                      className={secondary}
                    >
                      <Copy size={12} />
                      {copied === 'html' ? 'Copied' : 'Copy HTML'}
                    </button>
                    <button
                      type="button"
                      onClick={() => void copy(result.markdown, 'markdown')}
                      className={secondary}
                    >
                      <Copy size={12} />
                      {copied === 'markdown' ? 'Copied' : 'Copy Markdown'}
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        void copy(
                          result.uploaded.map((image) => image.url).join('\n'),
                          'urls',
                        )
                      }
                      className={secondary}
                    >
                      <Copy size={12} />
                      {copied === 'urls' ? 'Copied' : 'Copy URLs'}
                    </button>
                  </div>
                </div>

                {result.draft ? (
                  <a
                    href={result.draft.editUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-3 inline-flex items-center gap-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-[11px] font-medium text-emerald-300 transition hover:border-emerald-400"
                  >
                    Open draft {result.draft.aid} in {resultPlatform?.name ?? result.platform}
                    <ExternalLink size={12} />
                  </a>
                ) : null}

                {result.fatal ? (
                  <p className="mt-2 flex items-center gap-1.5 text-[11px] text-red-300 light:text-red-700">
                    <AlertTriangle size={12} />
                    Stopped after a fatal error. Refresh the cookie or try again later.
                  </p>
                ) : null}

                {result.uploaded.length ? (
                  <div className="mt-3 divide-y divide-ink-800 overflow-hidden rounded-lg border border-ink-800">
                    {result.uploaded.map((image) => (
                      <div key={image.name} className="flex items-center gap-2 px-3 py-2">
                        <span className="w-36 shrink-0 truncate font-mono text-[10px] text-ink-400">
                          {image.name}
                        </span>
                        <span className="min-w-0 flex-1 truncate font-mono text-[10px] text-ink-300">
                          {image.url}
                        </span>
                        <button
                          type="button"
                          onClick={() => void copy(image.url, `url:${image.name}`)}
                          className="grid h-6 w-6 shrink-0 place-items-center rounded text-ink-400 hover:bg-ink-800 hover:text-ink-0"
                          title="Copy URL"
                        >
                          {copied === `url:${image.name}` ? (
                            <Check size={12} className="text-emerald-400" />
                          ) : (
                            <Copy size={12} />
                          )}
                        </button>
                      </div>
                    ))}
                  </div>
                ) : null}

                {result.failed.length ? (
                  <div className="mt-3 rounded-lg border border-red-500/30 bg-red-500/5 p-2">
                    {result.failed.map((failure) => (
                      <p
                        key={failure.name}
                        className="text-[10px] text-red-300 light:text-red-700"
                      >
                        <span className="font-mono">{failure.name}</span>: {failure.error}
                      </p>
                    ))}
                  </div>
                ) : null}

                <details className="mt-3">
                  <summary className="cursor-pointer text-[11px] text-ink-400">HTML block</summary>
                  <pre className="mt-2 max-h-48 overflow-auto rounded bg-ink-950 p-2 text-[10px] leading-relaxed text-ink-300">
                    {result.html}
                  </pre>
                </details>
              </section>
            )
          ) : null}
        </div>
      </div>
      <Toasts />
    </div>
  )
}
