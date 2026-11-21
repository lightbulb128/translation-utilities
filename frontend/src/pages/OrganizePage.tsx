import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Combine,
  Droplets,
  FileArchive,
  FolderOpen,
  Loader2,
  Play,
  RefreshCw,
  ScanSearch,
  Scissors,
} from 'lucide-react'
import type { ComponentType, ReactNode } from 'react'
import { useCallback, useEffect, useState } from 'react'
import {
  api,
  type Job,
  type OrganizeFolderInfo,
  type OrganizeGrayScan,
  type OrganizeCompressSource,
  type OrganizeInfo,
  type OrganizeMergePlan,
  type OrganizeMergeSource,
  type OrganizeRunResult,
  type OrganizeSplitPlan,
  type OrganizeSplitSource,
} from '../api'
import { ConfirmAction } from '../components/ConfirmAction'
import { JobBar } from '../components/JobBar'
import { Link } from '../components/Link'
import { OrganizeLanding } from '../components/OrganizeLanding'
import { ThemeToggle } from '../components/ThemeToggle'
import { Toasts } from '../components/Toasts'
import { useStore } from '../store'

type ConfirmState =
  | { kind: 'gray'; names: string[]; ratio: number; sample: number }
  | { kind: 'transparency' }
  | { kind: 'compress' }
  | { kind: 'split' }
  | { kind: 'merge' }
  | {
      kind: 'runAll'
      grayNames: string[]
      grayRatio: number
      graySample: number
      replace: boolean
    }

const primary =
  'flex items-center gap-1.5 rounded-md bg-accent-500 px-3 py-1.5 text-[11px] font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40'
const secondary =
  'flex items-center gap-1.5 rounded-md border border-ink-700 px-3 py-1.5 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0 disabled:opacity-40'
const fieldLabel = 'text-[10px] uppercase tracking-wide text-ink-500'
const fieldHint = 'text-[10px] normal-case tracking-normal text-ink-600'
const control =
  'h-8 rounded-md border border-ink-700 bg-ink-850 px-2 text-[12px] text-ink-0 outline-none focus:border-accent-500'
const numberInput = `${control} w-20 font-mono`

const COMPRESS_FOLDERS: OrganizeCompressSource[] = ['original', 'transparency']
// Priority order: the first folder with images becomes the default.
const SPLIT_FOLDERS: OrganizeSplitSource[] = ['compressed', 'original', 'transparency']
const MERGE_FOLDERS: OrganizeMergeSource[] = [
  'censored',
  'compressed',
  'original',
  'transparency',
]

export function OrganizePage() {
  const runJob = useStore((state) => state.runJob)
  const notify = useStore((state) => state.notify)
  const job = useStore((state) => state.job)

  const [booting, setBooting] = useState(true)
  const [opening, setOpening] = useState(false)
  const [info, setInfo] = useState<OrganizeInfo | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [quality, setQuality] = useState(95)
  const [maxKb, setMaxKb] = useState(3000)
  const [downscaleFactor, setDownscaleFactor] = useState(1)
  const [outputFormat, setOutputFormat] = useState<'jpg' | 'png'>('jpg')
  const [compressSource, setCompressSource] =
    useState<OrganizeCompressSource>('original')
  const [transTolerance, setTransTolerance] = useState(10)
  const [transTarget, setTransTarget] = useState<'white' | 'black'>('white')
  const [transparencyFirst, setTransparencyFirst] = useState(false)
  const [splitSource, setSplitSource] =
    useState<OrganizeSplitSource>('compressed')
  const [mergeSource, setMergeSource] = useState<OrganizeMergeSource>('censored')
  const [target, setTarget] = useState(18)
  const [mergeQuality, setMergeQuality] = useState(95)
  const [mergeOutputFormat, setMergeOutputFormat] = useState<'jpg' | 'png'>('jpg')
  const [mergeCap, setMergeCap] = useState(true)
  const [mergeMaxKb, setMergeMaxKb] = useState(10240)
  const [grayRatioPct, setGrayRatioPct] = useState(98)
  const [graySample, setGraySample] = useState(3)
  const [gray, setGray] = useState<OrganizeGrayScan | null>(null)
  const [grayBusy, setGrayBusy] = useState(false)
  const [split, setSplit] = useState<OrganizeSplitPlan | null>(null)
  const [merge, setMerge] = useState<OrganizeMergePlan | null>(null)
  const [planBusy, setPlanBusy] = useState(false)
  const [convertGray, setConvertGray] = useState(true)
  const [confirm, setConfirm] = useState<ConfirmState | null>(null)
  const [lastRun, setLastRun] = useState<string | null>(null)

  const countOf = (name: OrganizeMergeSource) => (info ? info[name].count : 0)
  const compressOptions = COMPRESS_FOLDERS.filter((name) => countOf(name) > 0)
  const splitOptions = SPLIT_FOLDERS.filter((name) => countOf(name) > 0)
  const mergeOptions = MERGE_FOLDERS.filter((name) => countOf(name) > 0)
  const activeCompress: OrganizeCompressSource | undefined =
    compressOptions.includes(compressSource) ? compressSource : compressOptions[0]
  const activeSplit: OrganizeSplitSource | undefined = splitOptions.includes(splitSource)
    ? splitSource
    : splitOptions[0]
  const activeMerge: OrganizeMergeSource | undefined = mergeOptions.includes(mergeSource)
    ? mergeSource
    : mergeOptions[0]

  const largestKb = (name: OrganizeMergeSource | undefined) =>
    name && info ? Math.round(info[name].largestBytes / 1024) : 0
  // PNG shrinks only by dimensions, so its size field is a read-only estimate.
  const compressEstimateKb = Math.round(
    largestKb(activeCompress) * downscaleFactor,
  )
  const mergeEstimateKb = largestKb(activeMerge)

  const pickOutputFormat = useCallback((next: 'jpg' | 'png') => {
    setOutputFormat(next)
    if (next === 'jpg') {
      setQuality(95)
      setMaxKb(3000)
      setDownscaleFactor(1)
    } else {
      setQuality(100)
      setDownscaleFactor(0.25)
    }
  }, [])

  const pickMergeFormat = useCallback((next: 'jpg' | 'png') => {
    setMergeOutputFormat(next)
    if (next === 'jpg') {
      setMergeQuality(95)
      setMergeCap(true)
      setMergeMaxKb(10240)
    } else {
      setMergeQuality(100)
      setMergeCap(false)
    }
  }, [])

  const refresh = useCallback(async () => {
    setError(null)
    setPlanBusy(true)
    try {
      setInfo(await api.organizeInfo())
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPlanBusy(false)
    }
  }, [])

  useEffect(() => {
    let alive = true
    void (async () => {
      try {
        await api.workspace()
        const next = await api.organizeInfo()
        if (!alive) return
        setInfo(next)
      } catch (err) {
        if (alive) {
          setInfo(null)
          if (!(err instanceof Error) || err.message !== 'no workspace is open') {
            setError((err as Error).message)
          }
        }
      } finally {
        if (alive) setBooting(false)
      }
    })()
    return () => {
      alive = false
    }
  }, [])

  useEffect(() => {
    if (!info || !activeSplit) return
    const timer = window.setTimeout(() => {
      api
        .organizeSplitPlan(activeSplit)
        .then((plan) => setSplit(plan))
        .catch(() => setSplit(null))
    }, 250)
    return () => window.clearTimeout(timer)
  }, [activeSplit, info])

  useEffect(() => {
    if (!info || !activeMerge) return
    const timer = window.setTimeout(() => {
      setPlanBusy(true)
      api
        .organizeMergePlan(target, mergeOutputFormat, activeMerge)
        .then((plan) => setMerge(plan))
        .catch(() => setMerge(null))
        .finally(() => setPlanBusy(false))
    }, 250)
    return () => window.clearTimeout(timer)
  }, [activeMerge, info, mergeOutputFormat, target])

  const scanGray = useCallback(async () => {
    setError(null)
    setGrayBusy(true)
    try {
      const result = await api.organizeGray(grayRatioPct / 100, graySample)
      setGray(result)
      return result
    } catch (err) {
      setError((err as Error).message)
      setGray(null)
      return null
    } finally {
      setGrayBusy(false)
    }
  }, [grayRatioPct, graySample])

  const applyGray = useCallback(
    async (names: string[], ratio: number, sample: number) => {
      setGrayBusy(true)
      try {
        const result = await api.organizeGrayApply(names, ratio, sample)
        const skipped = result.skipped.length
        notify(
          'info',
          `Converted ${result.converted.length} image(s) to grayscale${skipped ? ` · ${skipped} skipped` : ''}`,
        )
        if (result.errors.length) notify('error', result.errors[0])
        setGray(null)
        await refresh()
      } catch (err) {
        notify('error', (err as Error).message)
      } finally {
        setGrayBusy(false)
      }
    },
    [notify, refresh],
  )

  const run = useCallback(
    async (starter: () => Promise<Job>) => {
      setError(null)
      const result = await runJob(starter)
      await refresh()
      return result
    },
    [refresh, runJob],
  )

  const runTransparency = useCallback(async () => {
    const result = await run(() =>
      api.organizeTransparency({
        tolerance: transTolerance,
        target: transTarget,
        overwrite: true,
      }),
    )
    if (result?.status === 'done') {
      const data = result.result as { errors?: string[] } | null
      if (data?.errors?.length) notify('error', data.errors[0])
      notify('info', result.message || 'Transparency finished')
    }
  }, [notify, run, transTarget, transTolerance])

  const runCompress = useCallback(async () => {
    if (!activeCompress) return
    const result = await run(() =>
      api.organizeCompress({
        source: activeCompress,
        quality,
        maxKb: outputFormat === 'png' ? 0 : maxKb,
        downscaleFactor,
        outputFormat,
        overwrite: true,
      }),
    )
    if (result?.status === 'done') {
      const data = result.result as { warnings?: string[]; errors?: string[] } | null
      if (data?.errors?.length) notify('error', data.errors[0])
      if (data?.warnings?.length) notify('error', data.warnings[0])
      notify('info', result.message || 'Compression finished')
    }
  }, [activeCompress, downscaleFactor, maxKb, notify, outputFormat, quality, run])

  const runSplit = useCallback(async () => {
    if (!activeSplit) return
    const result = await run(() => api.organizeSplit(true, activeSplit))
    if (result?.status === 'done') {
      const data = result.result as { skipped?: boolean; reason?: string } | null
      if (data?.skipped) notify('info', data.reason || 'Split skipped')
      else notify('info', result.message || 'Split finished')
    }
  }, [activeSplit, notify, run])

  const runMerge = useCallback(async () => {
    if (!activeMerge) return
    const result = await run(() =>
      api.organizeMerge({
        source: activeMerge,
        target,
        quality: mergeQuality,
        maxKb: mergeCap && mergeOutputFormat === 'jpg' ? mergeMaxKb : 0,
        outputFormat: mergeOutputFormat,
        overwrite: true,
      }),
    )
    if (result?.status === 'done') {
      const warnings = (result.result as { warnings?: string[] } | null)?.warnings ?? []
      if (warnings.length) notify('error', warnings[0])
      notify('info', result.message || 'Merge finished')
    }
  }, [
    activeMerge,
    mergeCap,
    mergeMaxKb,
    mergeOutputFormat,
    mergeQuality,
    notify,
    run,
    target,
  ])

  const runPipeline = useCallback(
    async (grayNames: string[], grayRatio: number, graySample: number) => {
      const result = await run(() =>
        api.organizeRun({
          grayNames,
          grayRatio,
          graySample,
          transparency: transparencyFirst,
          transparencyTolerance: transTolerance,
          transparencyTarget: transTarget,
          compressSource: activeCompress ?? 'original',
          splitSource: activeSplit ?? null,
          mergeSource: activeMerge ?? null,
          quality,
          maxKb: outputFormat === 'png' ? 0 : maxKb,
          downscaleFactor,
          outputFormat,
          target,
          mergeQuality,
          mergeMaxKb:
            mergeCap && mergeOutputFormat === 'jpg' ? mergeMaxKb : 0,
          mergeOutputFormat,
          overwrite: true,
        }),
      )
      if (result?.status !== 'done') return
      const data = result.result as unknown as OrganizeRunResult | null
      if (data?.compress?.errors?.length) notify('error', data.compress.errors[0])
      else if (data?.compress?.warnings?.length) notify('error', data.compress.warnings[0])
      if (data?.merge?.skipped) {
        notify('error', data.merge.reason || 'Merge was skipped')
      } else if (data?.split?.skipped) {
        notify('info', data.split.reason || 'Split was skipped')
      } else {
        notify('info', result.message || 'Organize complete')
      }
      if (data?.gray?.converted?.length) setGray(null)
      setLastRun(result.message || null)
    },
    [
      activeCompress,
      activeMerge,
      activeSplit,
      downscaleFactor,
      maxKb,
      mergeCap,
      mergeMaxKb,
      mergeOutputFormat,
      mergeQuality,
      notify,
      outputFormat,
      quality,
      run,
      target,
      transTarget,
      transTolerance,
      transparencyFirst,
    ],
  )

  const pickFolder = useCallback(async () => {
    setOpening(true)
    setError(null)
    try {
      const { path } = await api.pickFolder()
      if (!path) return
      await api.openWorkspace(path)
      setGray(null)
      setLastRun(null)
      await refresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setOpening(false)
    }
  }, [refresh])

  const openPath = useCallback(
    async (path: string) => {
      setOpening(true)
      setError(null)
      try {
        await api.openWorkspace(path)
        setGray(null)
        setLastRun(null)
        await refresh()
      } catch (err) {
        setError((err as Error).message)
      } finally {
        setOpening(false)
      }
    },
    [refresh],
  )

  const requestTransparency = useCallback(() => {
    if (!info) return
    if (info.transparency.count > 0) setConfirm({ kind: 'transparency' })
    else void runTransparency()
  }, [info, runTransparency])

  const requestCompress = useCallback(() => {
    if (!info) return
    if (info.compressed.count > 0) setConfirm({ kind: 'compress' })
    else void runCompress()
  }, [info, runCompress])

  const requestSplit = useCallback(() => {
    if (!activeSplit || !split?.canRun) return
    if (split.existing > 0) setConfirm({ kind: 'split' })
    else void runSplit()
  }, [activeSplit, runSplit, split])

  const requestMerge = useCallback(() => {
    if (!activeMerge || !merge?.feasible) return
    if (merge.existing > 0) setConfirm({ kind: 'merge' })
    else void runMerge()
  }, [activeMerge, merge, runMerge])

  const requestRunAll = useCallback(async () => {
    if (!info?.original.exists || info.original.count === 0) return
    let grayNames: string[] = []
    if (convertGray) {
      const scan = await scanGray()
      if (!scan) return
      grayNames = scan.candidates.map((candidate) => candidate.name)
    }
    const replace = [
      ...(transparencyFirst ? [info.transparency] : []),
      info.compressed,
      info.censored,
      info.merged,
    ].some((folder) => folder.count > 0)
    if (grayNames.length === 0 && !replace) {
      await runPipeline(grayNames, grayRatioPct / 100, graySample)
      return
    }
    setConfirm({
      kind: 'runAll',
      grayNames,
      grayRatio: grayRatioPct / 100,
      graySample,
      replace,
    })
  }, [
    convertGray,
    grayRatioPct,
    graySample,
    info,
    runPipeline,
    scanGray,
    transparencyFirst,
  ])

  const jobRunning = Boolean(job && (job.status === 'queued' || job.status === 'running'))
  const disabled = jobRunning || planBusy || opening || grayBusy
  const empty = !info?.original.exists || info.original.count === 0
  const mergeStale = Boolean(
    merge &&
      (merge.target !== target ||
        merge.outputFormat !== mergeOutputFormat ||
        (activeMerge !== undefined && merge.inputKind !== activeMerge)),
  )
  const splitStale = Boolean(
    split && activeSplit !== undefined && split.inputKind !== activeSplit,
  )

  if (booting) {
    return (
      <div className="grid h-full place-items-center bg-ink-950 text-[12px] text-ink-600">
        connecting…
      </div>
    )
  }

  if (!info) {
    return (
      <div className="h-full">
        <OrganizeLanding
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
              <div className="text-[10px] uppercase tracking-wide text-ink-400">Organize</div>
            </div>
          </div>

          <div className="mx-2 h-6 w-px bg-ink-800" />

          <button
            type="button"
            onClick={() => void pickFolder()}
            title={info.root}
            className="flex min-w-0 items-center gap-2 rounded-md border border-ink-700 bg-ink-850 px-2 py-1 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
          >
            <FolderOpen size={13} className="shrink-0" />
            <span className="truncate font-mono">{shortPath(info.root)}</span>
          </button>

          <div className="ml-auto flex items-center gap-1">
            <span className="w-[62px] text-[10px] text-ink-400">
              {planBusy ? 'checking…' : jobRunning ? 'working…' : 'ready'}
            </span>
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={disabled}
              title="Re-scan the final folders"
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
        <div className="border-b border-red-500/30 bg-red-500/10 px-3 py-1.5 text-[11px] text-red-300 light:text-red-700">
          {error}
        </div>
      ) : null}

      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-[980px] px-6 py-6">
          <div className="mb-5 flex flex-wrap items-center gap-3 rounded-xl border border-ink-800 bg-ink-900 p-4">
            <div className="min-w-0 flex-1">
              <h1 className="text-sm font-semibold text-ink-0">Organize final output</h1>
              <p className="mt-1 text-[11px] leading-relaxed text-ink-400">
                {empty
                  ? 'Put finished translated pages in final/original/, then refresh.'
                  : `${outputFormat.toUpperCase()} ${outputFormat === 'jpg' ? `q${quality}` : pngQualityHint(quality)} · scale ${downscaleFactor} · transparency ${transparencyFirst ? `${transTarget} ±${transTolerance}` : 'off'} · compressed ${outputFormat === 'png' ? 'no cap' : maxKb > 0 ? `${maxKb} KB max` : 'no cap'} · merge ${mergeOutputFormat.toUpperCase()} ${mergeOutputFormat === 'jpg' ? `q${mergeQuality}` : pngQualityHint(mergeQuality)} · ${mergeCap && mergeOutputFormat === 'jpg' ? `${mergeMaxKb} KB max` : 'no cap'} · target ${target}`}
              </p>
            </div>
            <label className="flex items-center gap-1.5 text-[11px] text-ink-400">
              <input
                type="checkbox"
                checked={convertGray}
                onChange={(event) => setConvertGray(event.target.checked)}
                className="accent-accent-500"
              />
              Convert gray first
            </label>
            <label className="flex items-center gap-1.5 text-[11px] text-ink-400">
              <input
                type="checkbox"
                checked={transparencyFirst}
                onChange={(event) => setTransparencyFirst(event.target.checked)}
                className="accent-accent-500"
              />
              Transparency first
            </label>
            <button
              type="button"
              onClick={() => void requestRunAll()}
              disabled={disabled || empty}
              className={primary}
            >
              {jobRunning ? <Loader2 size={13} className="animate-spin" /> : <Play size={13} />}
              Run all
            </button>
          </div>

          {empty ? (
            <div className="mb-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-amber-200 light:text-amber-800">
              <div className="flex items-center gap-2 text-[12px] font-semibold">
                <AlertTriangle size={15} />
                No finished pages found
              </div>
              <p className="mt-1 text-[11px] leading-relaxed">
                Create <code className="rounded bg-ink-850 px-1 py-0.5 font-mono">final/original/</code>{' '}
                inside {info.root} and add the translated pages there (PNG, JPEG, BMP,
                WebP or TIFF).
              </p>
              <button
                type="button"
                onClick={() => void refresh()}
                disabled={disabled}
                className="mt-3 rounded-md border border-amber-500/40 px-3 py-1.5 text-[11px] text-amber-100 transition hover:border-amber-400 disabled:opacity-40 light:text-amber-900"
              >
                Refresh
              </button>
            </div>
          ) : null}

          <div className="flex flex-col gap-4">
            <StepCard
              icon={ScanSearch}
              step={1}
              title="Grayscale check"
              description="Find effectively gray pages and overwrite them as grayscale."
              action={
                <div className="ml-auto flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void scanGray()}
                    disabled={disabled || empty}
                    className={secondary}
                  >
                    {grayBusy ? (
                      <Loader2 size={12} className="animate-spin" />
                    ) : (
                      <ScanSearch size={12} />
                    )}
                    Check
                  </button>
                  {gray && gray.candidates.length > 0 ? (
                    <button
                      type="button"
                      onClick={() =>
                        setConfirm({
                          kind: 'gray',
                          names: gray.candidates.map((item) => item.name),
                          ratio: grayRatioPct / 100,
                          sample: graySample,
                        })
                      }
                      disabled={disabled || empty}
                      className={primary}
                    >
                      <CheckCircle2 size={12} />
                      Convert {gray.candidates.length}
                    </button>
                  ) : null}
                </div>
              }
            >
              <FolderLine folder={info.original} />
              <div className="mt-3 flex flex-wrap items-start gap-3">
                <NumberField
                  label="Gray ratio (%)"
                  value={grayRatioPct}
                  min={1}
                  max={100}
                  onChange={(value) => {
                    setGrayRatioPct(value)
                    setGray(null)
                  }}
                />
                <label className={`flex flex-col gap-1 ${fieldLabel}`}>
                  <span>Sample</span>
                  <select
                    value={graySample}
                    onChange={(event) => {
                      setGraySample(Number(event.target.value))
                      setGray(null)
                    }}
                    className={`${control} w-28`}
                  >
                    <option value={1}>All pixels</option>
                    <option value={3}>1 in 3×3</option>
                    <option value={5}>1 in 5×5</option>
                  </select>
                </label>
              </div>
              {gray ? (
                <div className="mt-3 space-y-2">
                  <p className="text-[11px] text-ink-400">
                    {gray.total} image(s) checked at{' '}
                    {gray.sample === 1
                      ? 'full resolution'
                      : `1 in ${gray.sample}×${gray.sample}`}{' '}
                    · gray ratio {Math.round(gray.ratio * 100)}% ·{' '}
                    <span
                      className={
                        gray.candidates.length
                          ? 'text-amber-300 light:text-amber-700'
                          : 'text-emerald-300 light:text-emerald-700'
                      }
                    >
                      {gray.candidates.length} candidate(s)
                    </span>
                  </p>
                  {gray.candidates.length > 0 ? (
                    <div className="scroll-thin max-h-32 overflow-y-auto rounded border border-ink-800 bg-ink-950/40 p-2">
                      <ul className="space-y-0.5 font-mono text-[10px] text-ink-400">
                        {gray.candidates.map((candidate) => (
                          <li key={candidate.name}>
                            {candidate.name} · {candidate.mode} ·{' '}
                            {(candidate.grayRatio * 100).toFixed(1)}% gray
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : (
                    <p className="text-[11px] text-ink-500">
                      Every RGB/RGBA page is genuinely color; nothing to convert.
                    </p>
                  )}
                  <Problems items={gray.errors} tone="error" />
                </div>
              ) : (
                <p className="mt-2 text-[11px] text-ink-500">
                  Run a check to list the pages that would be converted.
                </p>
              )}
            </StepCard>

            <StepCard
              icon={Droplets}
              step={2}
              title="Transparency"
              description="Make target-colour pixels transparent; writes PNG to final/transparency/."
              action={
                <button
                  type="button"
                  onClick={requestTransparency}
                  disabled={disabled || empty}
                  className={`${primary} ml-auto`}
                >
                  <Droplets size={12} />
                  Make transparent
                </button>
              }
            >
              <FolderLine folder={info.transparency} />
              <div className="mt-3 flex flex-wrap items-start gap-3">
                <NumberField
                  label="Tolerance"
                  value={transTolerance}
                  min={0}
                  max={255}
                  onChange={setTransTolerance}
                  hint="max channel distance"
                />
                <label className={`flex flex-col gap-1 ${fieldLabel}`}>
                  <span>Target</span>
                  <select
                    value={transTarget}
                    onChange={(event) => {
                      const next = event.target.value
                      if (next === 'white' || next === 'black') setTransTarget(next)
                    }}
                    className={`${control} w-28`}
                  >
                    <option value="white">White</option>
                    <option value="black">Black</option>
                  </select>
                </label>
              </div>
            </StepCard>

            <StepCard
              icon={FileArchive}
              step={3}
              title="Compress"
              description="Resize and write the selected pages to final/compressed/."
              action={
                <button
                  type="button"
                  onClick={requestCompress}
                  disabled={disabled || !activeCompress}
                  className={`${primary} ml-auto`}
                >
                  <FileArchive size={12} />
                  Compress
                </button>
              }
            >
              <FolderLine folder={info.compressed} />
              <div className="mt-3 flex flex-wrap items-start gap-3">
                <SourcePicker
                  label="Input"
                  value={activeCompress}
                  folders={compressOptions}
                  counts={(name) => countOf(name)}
                  onChange={setCompressSource}
                />
                <NumberField
                  label="Quality"
                  value={quality}
                  min={1}
                  max={100}
                  onChange={setQuality}
                  hint={outputFormat === 'png' ? pngQualityHint(quality) : undefined}
                />
                <NumberField
                  label="Max size (KB)"
                  value={outputFormat === 'png' ? compressEstimateKb : maxKb}
                  min={0}
                  max={200000}
                  onChange={setMaxKb}
                  hint={
                    outputFormat === 'png'
                      ? 'largest input × scale (estimate)'
                      : '0 = no size cap'
                  }
                  disabled={outputFormat === 'png'}
                />
                <DecimalField
                  key={downscaleFactor}
                  label="Pixel-area scale"
                  value={downscaleFactor}
                  min={0.01}
                  max={1}
                  step={0.01}
                  onChange={setDownscaleFactor}
                  hint="0.5 = half the pixels"
                />
                <label className={`flex flex-col gap-1 ${fieldLabel}`}>
                  <span>Output type</span>
                  <select
                    value={outputFormat}
                    onChange={(event) => {
                      const next = event.target.value
                      if (next === 'jpg' || next === 'png') pickOutputFormat(next)
                    }}
                    className={`${control} w-24`}
                  >
                    <option value="jpg">JPG</option>
                    <option value="png">PNG</option>
                  </select>
                </label>
              </div>
            </StepCard>

            <StepCard
              icon={Scissors}
              step={4}
              title="Split censored pages"
              description="Each x/xc pair keeps xc and drops x."
              action={
                <button
                  type="button"
                  onClick={requestSplit}
                  disabled={disabled || !split?.canRun || splitStale}
                  className={`${primary} ml-auto`}
                >
                  <Scissors size={12} />
                  Build censored
                </button>
              }
            >
              {activeSplit && split ? (
                <div className="space-y-2">
                  <FolderLine folder={info.censored} />
                  <div className="flex flex-wrap items-start gap-3">
                    <SourcePicker
                      label="Input"
                      value={activeSplit}
                      folders={splitOptions}
                      counts={countOf}
                      onChange={setSplitSource}
                    />
                  </div>
                  <p className="text-[11px] text-ink-400">
                    Input: <span className="font-mono">{shortPath(split.inputDir)}</span> ·{' '}
                    {split.total} image(s) ·{' '}
                    <span
                      className={
                        split.pairs.length
                          ? 'text-ink-200'
                          : 'text-amber-300 light:text-amber-700'
                      }
                    >
                      {split.pairs.length} pair(s)
                    </span>
                    {splitStale ? (
                      <span className="ml-2 text-ink-500">refreshing plan…</span>
                    ) : null}
                  </p>
                  {split.pairs.length > 0 ? (
                    <ul className="space-y-0.5 font-mono text-[10px] text-ink-400">
                      {split.pairs.slice(0, 8).map((pair) => (
                        <li key={pair.base}>
                          {pair.base}: {pair.uncensored.join(', ') || '—'} → {pair.censored}{' '}
                          becomes {pair.output}
                        </li>
                      ))}
                      {split.pairs.length > 8 ? (
                        <li>…and {split.pairs.length - 8} more</li>
                      ) : null}
                    </ul>
                  ) : (
                    <p className="text-[11px] text-ink-500">{split.reason}</p>
                  )}
                  {split.pairs.length === 0 && info.censored.count > 0 ? (
                    <p className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[11px] text-amber-200 light:text-amber-800">
                      final/censored/ still contains {info.censored.count} image(s) from an
                      earlier run. Merge ignores them while the current input has no x/xc
                      pairs.
                    </p>
                  ) : null}
                  <Problems items={split.problems} tone="error" />
                  <Problems items={split.warnings} tone="warn" />
                </div>
              ) : (
                <p className="mt-2 text-[11px] text-ink-500">
                  No input yet; compress or add pages to final/original/ first.
                </p>
              )}
            </StepCard>

            <StepCard
              icon={Combine}
              step={5}
              title="Merge for upload"
              description="Keep 01/01a and spreads, merge the rest into the target page count."
              action={
                <button
                  type="button"
                  onClick={requestMerge}
                  disabled={disabled || !merge?.feasible || mergeStale}
                  className={`${primary} ml-auto`}
                >
                  <Combine size={12} />
                  Merge
                </button>
              }
            >
              {activeMerge && merge ? (
                <div className="space-y-2">
                  <FolderLine folder={info.merged} />
                  <SourcePicker
                    label="Input"
                    value={activeMerge}
                    folders={mergeOptions}
                    counts={countOf}
                    onChange={setMergeSource}
                  />
                  <div className="flex flex-wrap items-start gap-3">
                    <NumberField
                      label="Target"
                      value={target}
                      min={1}
                      max={500}
                      onChange={setTarget}
                    />
                    <NumberField
                      label="Quality"
                      value={mergeQuality}
                      min={1}
                      max={100}
                      onChange={setMergeQuality}
                      hint={
                        mergeOutputFormat === 'png'
                          ? pngQualityHint(mergeQuality)
                          : undefined
                      }
                    />
                    <label className={`flex flex-col gap-1 ${fieldLabel}`}>
                      <span>Output type</span>
                      <select
                        value={mergeOutputFormat}
                        onChange={(event) => {
                          const next = event.target.value
                          if (next === 'jpg' || next === 'png') {
                            pickMergeFormat(next)
                          }
                        }}
                        className={`${control} w-24`}
                      >
                        <option value="jpg">JPG</option>
                        <option value="png">PNG</option>
                      </select>
                    </label>
                    <label className={`flex flex-col gap-1 ${fieldLabel}`}>
                      <span>&nbsp;</span>
                      <span className="flex h-8 items-center gap-1.5 text-[11px] normal-case tracking-normal text-ink-300">
                        <input
                          type="checkbox"
                          checked={mergeCap && mergeOutputFormat === 'jpg'}
                          onChange={(event) => setMergeCap(event.target.checked)}
                          disabled={mergeOutputFormat === 'png'}
                          className="accent-accent-500 disabled:opacity-40"
                        />
                        Limit merged size
                      </span>
                    </label>
                    <NumberField
                      label="Max size (KB)"
                      value={mergeOutputFormat === 'png' ? mergeEstimateKb : mergeMaxKb}
                      min={0}
                      max={204800}
                      onChange={setMergeMaxKb}
                      hint={
                        mergeOutputFormat === 'png'
                          ? 'largest input × 1 (estimate)'
                          : '10240 KB default'
                      }
                      disabled={mergeOutputFormat === 'png' || !mergeCap}
                    />
                  </div>
                  <p className="text-[11px] text-ink-400">
                    Input: <span className="font-mono">{shortPath(merge.inputDir)}</span> ·{' '}
                    {merge.total} image(s) · keeps {merge.fixedCount} ·{' '}
                    {merge.feasible
                      ? `merges ${merge.singleCount} into ${merge.batchCount} batch(es)`
                      : `${merge.runs.length} mergeable run(s)`}
                    {mergeStale ? (
                      <span className="ml-2 text-ink-500">refreshing plan…</span>
                    ) : null}
                  </p>
                  {merge.feasible ? (
                    <p className="text-[11px] text-ink-400">
                      Output: {merge.outputCount} image(s) in final/merged/ (target{' '}
                      {merge.target})
                    </p>
                  ) : null}
                  {merge.fixed.length > 0 ? (
                    <p className="font-mono text-[10px] text-ink-500">
                      Kept: {merge.fixed.map((item) => item.source).join(', ')}
                    </p>
                  ) : null}
                  {merge.feasible ? (
                    <div className="space-y-0.5">
                      {merge.runs.slice(0, 6).map((run) => (
                        <p
                          key={run.batches[0]?.output ?? run.pages[0]}
                          className="font-mono text-[10px] text-ink-500"
                        >
                          {run.pages[0]}–{run.pages[run.pages.length - 1]} →{' '}
                          {run.batches.map((batch) => batch.output).join(', ')}
                        </p>
                      ))}
                      {merge.runs.length > 6 ? (
                        <p className="text-[10px] text-ink-600">
                          …and {merge.runs.length - 6} more run(s)
                        </p>
                      ) : null}
                    </div>
                  ) : (
                    <p className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[11px] text-amber-200 light:text-amber-800">
                      {merge.reason}
                    </p>
                  )}
                  <Problems items={merge.problems} tone="error" />
                  <Problems items={merge.warnings} tone="warn" />
                </div>
              ) : (
                <p className="mt-2 text-[11px] text-ink-500">
                  No mergeable input yet; compress or add pages first.
                </p>
              )}
            </StepCard>
          </div>

          {lastRun ? (
            <p className="mt-4 text-[11px] text-ink-500">Last run: {lastRun}</p>
          ) : null}
        </div>
      </div>

      {confirm ? (
        <ConfirmDialog
          state={confirm}
          info={info}
          target={target}
          convertGray={convertGray}
          outputFormat={outputFormat}
          mergeOutputFormat={mergeOutputFormat}
          transTolerance={transTolerance}
          transTarget={transTarget}
          transparencyFirst={transparencyFirst}
          compressSource={activeCompress}
          splitSource={activeSplit}
          mergeSource={activeMerge}
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            const state = confirm
            setConfirm(null)
            if (state.kind === 'gray') void applyGray(state.names, state.ratio, state.sample)
            else if (state.kind === 'transparency') void runTransparency()
            else if (state.kind === 'compress') void runCompress()
            else if (state.kind === 'split') void runSplit()
            else if (state.kind === 'merge') void runMerge()
            else void runPipeline(state.grayNames, state.grayRatio, state.graySample)
          }}
        />
      ) : null}

      <Toasts />
    </div>
  )
}

function StepCard({
  icon: Icon,
  step,
  title,
  description,
  action,
  children,
}: {
  icon: ComponentType<{ size?: number; className?: string }>
  step: number
  title: string
  description: string
  action: ReactNode
  children: ReactNode
}) {
  return (
    <section className="rounded-xl border border-ink-800 bg-ink-900 p-4">
      <div className="flex items-start gap-3">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-accent-500/15 text-accent-300">
          <Icon size={16} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-semibold uppercase tracking-wide text-ink-500">
              Step {step}
            </span>
            <h2 className="text-[13px] font-semibold text-ink-0">{title}</h2>
          </div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-ink-400">{description}</p>
        </div>
        {action}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  )
}

function FolderLine({ folder }: { folder: OrganizeFolderInfo }) {
  return (
    <p className="font-mono text-[11px] text-ink-500">
      {shortPath(folder.path)} · {folder.exists ? `${folder.count} image(s)` : 'missing'}
    </p>
  )
}

function NumberField({
  label,
  value,
  min,
  max,
  onChange,
  hint,
  disabled = false,
}: {
  label: string
  value: number
  min: number
  max: number
  onChange: (value: number) => void
  hint?: string
  disabled?: boolean
}) {
  return (
    <label className={`flex flex-col gap-1 ${fieldLabel}`}>
      <span>{label}</span>
      <input
        type="number"
        min={min}
        max={max}
        value={value}
        title={hint}
        disabled={disabled}
        onChange={(event) => {
          const next = Math.round(Number(event.target.value) || 0)
          onChange(Math.max(min, Math.min(max, next)))
        }}
        className={`${numberInput} disabled:opacity-40`}
      />
      {hint ? <span className={fieldHint}>{hint}</span> : null}
    </label>
  )
}

function SourcePicker<T extends string>({
  label,
  value,
  folders,
  counts,
  onChange,
}: {
  label: string
  value: T | undefined
  folders: T[]
  counts: (name: T) => number
  onChange: (value: T) => void
}) {
  return (
    <label className={`flex flex-col gap-1 ${fieldLabel}`}>
      <span>{label}</span>
      <select
        value={value ?? ''}
        onChange={(event) => onChange(event.target.value as T)}
        disabled={folders.length === 0}
        className={`${control} w-48 disabled:opacity-50`}
      >
        {folders.length === 0 ? <option value="">missing</option> : null}
        {folders.map((name) => (
          <option key={name} value={name}>
            {name} · {counts(name)} image(s)
          </option>
        ))}
      </select>
    </label>
  )
}

function DecimalField({
  label,
  value,
  min,
  max,
  step,
  onChange,
  hint,
}: {
  label: string
  value: number
  min: number
  max: number
  step: number
  onChange: (value: number) => void
  hint?: string
}) {
  const [draft, setDraft] = useState(String(value))

  const commit = () => {
    const parsed = Number(draft)
    if (!Number.isFinite(parsed) || draft.trim() === '') {
      setDraft(String(value))
      return
    }
    const next = Math.max(min, Math.min(max, parsed))
    onChange(next)
    setDraft(String(next))
  }

  return (
    <label className={`flex flex-col gap-1 ${fieldLabel}`}>
      <span>{label}</span>
      <input
        type="number"
        min={min}
        max={max}
        step={step}
        value={draft}
        title={hint}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            commit()
            event.currentTarget.blur()
          } else if (event.key === 'Escape') {
            setDraft(String(value))
            event.currentTarget.blur()
          }
        }}
        className={numberInput}
      />
      {hint ? <span className={fieldHint}>{hint}</span> : null}
    </label>
  )
}

function Problems({ items, tone }: { items: string[]; tone: 'error' | 'warn' }) {
  if (!items.length) return null
  const style =
    tone === 'error'
      ? 'border-red-500/30 bg-red-500/10 text-red-300 light:text-red-700'
      : 'border-amber-500/30 bg-amber-500/10 text-amber-200 light:text-amber-800'
  return (
    <ul
      className={`scroll-thin max-h-24 space-y-0.5 overflow-y-auto rounded border px-2 py-1.5 text-[10px] ${style}`}
    >
      {items.slice(0, 6).map((item, index) => (
        <li key={`${index}-${item}`}>{item}</li>
      ))}
      {items.length > 6 ? <li>…and {items.length - 6} more</li> : null}
    </ul>
  )
}

function ConfirmDialog({
  state,
  info,
  target,
  convertGray,
  outputFormat,
  mergeOutputFormat,
  transTolerance,
  transTarget,
  transparencyFirst,
  compressSource,
  splitSource,
  mergeSource,
  onCancel,
  onConfirm,
}: {
  state: ConfirmState
  info: OrganizeInfo
  target: number
  convertGray: boolean
  outputFormat: 'jpg' | 'png'
  mergeOutputFormat: 'jpg' | 'png'
  transTolerance: number
  transTarget: 'white' | 'black'
  transparencyFirst: boolean
  compressSource: OrganizeCompressSource | undefined
  splitSource: OrganizeSplitSource | undefined
  mergeSource: OrganizeMergeSource | undefined
  onCancel: () => void
  onConfirm: () => void
}) {
  if (state.kind === 'gray') {
    const sample = state.names.slice(0, 5).join(', ')
    return (
      <ConfirmAction
        title="Convert to grayscale?"
        confirmLabel={`Convert ${state.names.length} file(s)`}
        onCancel={onCancel}
        onConfirm={onConfirm}
        message={
          <>
            {state.names.length} RGB/RGBA image(s) in <code>final/original/</code> are
            effectively grayscale at a {Math.round(state.ratio * 100)}% ratio (
            {state.sample === 1 ? 'full resolution' : `1 in ${state.sample}×${state.sample}`}
            ) and will be overwritten in place. This cannot be undone.
            {sample ? (
              <span className="mt-2 block font-mono text-[10px]">
                {sample}
                {state.names.length > 5 ? ' …' : ''}
              </span>
            ) : null}
          </>
        }
      />
    )
  }

  if (state.kind === 'transparency') {
    return (
      <ConfirmAction
        title="Replace transparent images?"
        confirmLabel="Replace and make transparent"
        onCancel={onCancel}
        onConfirm={onConfirm}
        message={
          <>
            <code>final/transparency/</code> already contains {info.transparency.count}{' '}
            image(s). They will be replaced with PNGs whose {transTarget} pixels within{' '}
            {transTolerance} become transparent.
          </>
        }
      />
    )
  }

  if (state.kind === 'compress') {
    return (
      <ConfirmAction
        title="Replace compressed images?"
        confirmLabel="Replace and compress"
        onCancel={onCancel}
        onConfirm={onConfirm}
        message={
          <>
            <code>final/compressed/</code> already contains {info.compressed.count} image(s).
            They will be replaced with fresh {outputFormat.toUpperCase()} images.
          </>
        }
      />
    )
  }

  if (state.kind === 'split') {
    return (
      <ConfirmAction
        title="Replace censored images?"
        confirmLabel="Replace and split"
        onCancel={onCancel}
        onConfirm={onConfirm}
        message={
          <>
            <code>final/censored/</code> already contains {info.censored.count} image(s).
            They will be replaced by this run.
          </>
        }
      />
    )
  }

  if (state.kind === 'merge') {
    return (
      <ConfirmAction
        title="Replace merged images?"
        confirmLabel="Replace and merge"
        onCancel={onCancel}
        onConfirm={onConfirm}
        message={
          <>
            <code>final/merged/</code> already contains {info.merged.count} image(s).
            They will be replaced with {mergeOutputFormat.toUpperCase()} images.
          </>
        }
      />
    )
  }

  const folders = [
    ...(transparencyFirst ? [info.transparency] : []),
    info.compressed,
    info.censored,
    info.merged,
  ].filter((folder) => folder.count > 0)
  return (
    <ConfirmAction
      title="Run all steps?"
      confirmLabel="Run all"
      onCancel={onCancel}
      onConfirm={onConfirm}
      message={
        <span className="block space-y-1">
          <span className="block">
            {state.grayNames.length > 0
              ? `${state.grayNames.length} effectively gray image(s) will be overwritten before compressing.`
              : convertGray
                ? 'No grayscale candidates were found.'
                : 'Grayscale conversion is off.'}
          </span>
          {state.replace ? (
            <span className="block text-amber-300 light:text-amber-700">
              Existing outputs will be replaced:{' '}
              {folders
                .map((folder) => `${folder.path.split(/[\\/]/).pop()} (${folder.count})`)
                .join(', ')}
              .
            </span>
          ) : null}
          {transparencyFirst ? (
            <span className="block">
              Transparency runs first: {transTarget} pixels within {transTolerance} become
              alpha 0 in final/transparency/.
            </span>
          ) : null}
          <span className="block text-ink-500">
            Inputs: compress {compressSource ?? 'missing'} · split{' '}
            {splitSource ?? 'missing'} · merge {mergeSource ?? 'missing'}. Compressed
            pages are {outputFormat.toUpperCase()}; merged pages are{' '}
            {mergeOutputFormat.toUpperCase()}.
          </span>
          <span className="block">
            Compress at the selected pixel-area scale and output type, then split and merge
            to a target of {target} image(s).
          </span>
          <span className="block text-ink-500">
            Merge is skipped if the target cannot fit the kept pages and runs.
          </span>
        </span>
      }
    />
  )
}

function pngColours(quality: number): number | null {
  if (quality >= 100) return null
  const levels = Math.max(2, Math.round(2 ** (1 + (7 * quality) / 100)))
  return levels ** 3
}

function formatColours(count: number) {
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M colours`
  if (count >= 1_000) return `${Math.round(count / 1_000)}k colours`
  return `${count} colours`
}

function pngQualityHint(quality: number) {
  const colours = pngColours(quality)
  return colours === null ? 'lossless' : formatColours(colours)
}

function shortPath(path: string) {
  if (!path) return ''
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.length <= 2 ? path : `…/${parts.slice(-2).join('/')}`
}
