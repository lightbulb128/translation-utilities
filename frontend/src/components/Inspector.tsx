import { useState } from 'react'
import type { PageInfo, PageTransform, SizeMode, SizePolicy, SizeSpec } from '../api'
import { clampCrop, recenterCrop, rotatedSize, roundAngle } from '../lib/geometry'

type Props = {
  page: PageInfo
  index: number
  total: number
  busy: boolean
  genMode: SizeMode
  genSize: SizeSpec
  onChange: (patch: Partial<PageTransform>) => void
  onGenModeChange: (mode: SizeMode) => void
  onGenSizeChange: (size: SizeSpec) => void
  onDetectPage: () => void
  onDetectAll: (policy: SizePolicy) => void
  onExportPage: () => void
  onReset: () => void
}

export function Inspector({
  page,
  index,
  total,
  busy,
  genMode,
  genSize,
  onChange,
  onGenModeChange,
  onGenSizeChange,
  onDetectPage,
  onDetectAll,
  onExportPage,
  onReset,
}: Props) {
  const { angle, crop, scaleX, scaleY, status, warning } = page.transform
  const frame = rotatedSize(angle, page.width, page.height)
  const [lockAspect, setLockAspect] = useState(true)
  const [policy, setPolicy] = useState<SizePolicy>('interior')
  const customSizeInvalid = genMode === 'custom' && (genSize.w <= 0 || genSize.h <= 0)

  const setAngle = (value: number) => {
    const rounded = roundAngle(value)
    const next = recenterCrop(crop, angle, rounded, page.width, page.height)
    onChange({ angle: rounded, crop: next })
  }

  const nudgeAngle = (delta: number) => setAngle(angle + delta)

  const setScale = (axis: 'x' | 'y', value: number) => {
    const next = Math.min(4, Math.max(0.1, value))
    if (lockAspect) onChange({ scaleX: next, scaleY: next })
    else onChange(axis === 'x' ? { scaleX: next } : { scaleY: next })
  }

  const outputW = Math.round(crop.w * scaleX)
  const outputH = Math.round(crop.h * scaleY)

  return (
    <aside className="flex h-full w-[300px] shrink-0 flex-col border-l border-ink-800 bg-ink-900">
      <div className="border-b border-ink-800 px-4 py-3">
        <div className="flex items-baseline justify-between">
          <h2 className="text-sm font-semibold text-ink-0">{page.name}</h2>
          <span className="text-[11px] text-ink-400">
            {index + 1} / {total}
          </span>
        </div>
        <div className="mt-1 flex items-center gap-2 text-[11px] text-ink-400">
          <span className="font-mono">
            {page.width} × {page.height}
          </span>
          <span>·</span>
          <span>{page.dpi ? `${Math.round(page.dpi)} DPI` : 'no DPI'}</span>
          <span>·</span>
          <span>{page.mode}</span>
        </div>
        <div className="mt-2 flex items-center gap-2">
          <StatusChip status={status} warning={warning} />
        </div>
        {warning ? (
          <p className="mt-2 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] leading-snug text-amber-300 light:text-amber-700">
            {warning}
          </p>
        ) : null}
      </div>

      <div className="scroll-thin flex-1 overflow-y-auto">
        <Section title="Rotation">
          <div className="flex items-center gap-2">
            <NumberInput
              value={angle}
              digits={3}
              onChange={setAngle}
              className="w-[92px]"
            />
            <span className="text-[11px] text-ink-400">deg</span>
            <div className="ml-auto flex gap-1">
              <MiniButton onClick={() => nudgeAngle(-0.1)}>−0.1</MiniButton>
              <MiniButton onClick={() => nudgeAngle(0.1)}>+0.1</MiniButton>
            </div>
          </div>
          <input
            type="range"
            min={-15}
            max={15}
            step={0.01}
            value={Math.min(15, Math.max(-15, angle))}
            onChange={(event) => setAngle(Number(event.target.value))}
            className="mt-3 w-full accent-accent-500"
          />
          <div className="mt-2 flex gap-1">
            <MiniButton onClick={() => nudgeAngle(-90)}>−90°</MiniButton>
            <MiniButton onClick={() => setAngle(0)}>0°</MiniButton>
            <MiniButton onClick={() => nudgeAngle(90)}>+90°</MiniButton>
          </div>
          <p className="mt-2 text-[11px] leading-snug text-ink-400">
            Frame after rotation: <span className="font-mono">{frame.w} × {frame.h}</span>
          </p>
        </Section>

        <Section title="Crop">
          <div className="grid grid-cols-2 gap-2">
            <Labeled label="X">
              <NumberInput
                value={crop.x}
                onChange={(value) => onChange({ crop: clampCrop({ ...crop, x: value }, frame.w, frame.h) })}
              />
            </Labeled>
            <Labeled label="Y">
              <NumberInput
                value={crop.y}
                onChange={(value) => onChange({ crop: clampCrop({ ...crop, y: value }, frame.w, frame.h) })}
              />
            </Labeled>
            <Labeled label="Width">
              <NumberInput
                value={crop.w}
                min={1}
                onChange={(value) => onChange({ crop: clampCrop({ ...crop, w: value }, frame.w, frame.h) })}
              />
            </Labeled>
            <Labeled label="Height">
              <NumberInput
                value={crop.h}
                min={1}
                onChange={(value) => onChange({ crop: clampCrop({ ...crop, h: value }, frame.w, frame.h) })}
              />
            </Labeled>
          </div>
          <div className="mt-2 flex gap-1">
            <MiniButton
              onClick={() =>
                onChange({ crop: clampCrop({ x: 0, y: 0, w: frame.w, h: frame.h }, frame.w, frame.h) })
              }
            >
              Fill frame
            </MiniButton>
            <MiniButton
              onClick={() =>
                onChange({
                  crop: clampCrop(
                    { x: (frame.w - crop.w) / 2, y: (frame.h - crop.h) / 2, w: crop.w, h: crop.h },
                    frame.w,
                    frame.h,
                  ),
                })
              }
            >
              Center
            </MiniButton>
          </div>
        </Section>

        <Section title="Stretch">
          <div className="grid grid-cols-2 gap-2">
            <Labeled label="Scale X">
              <NumberInput value={scaleX} digits={3} min={0.1} max={4} onChange={(value) => setScale('x', value)} />
            </Labeled>
            <Labeled label="Scale Y">
              <NumberInput value={scaleY} digits={3} min={0.1} max={4} onChange={(value) => setScale('y', value)} />
            </Labeled>
          </div>
          <label className="mt-2 flex cursor-pointer items-center gap-2 text-[11px] text-ink-400">
            <input
              type="checkbox"
              checked={lockAspect}
              onChange={(event) => setLockAspect(event.target.checked)}
              className="accent-accent-500"
            />
            Keep X and Y equal
          </label>
          <div className="mt-2 rounded border border-ink-700 bg-ink-850 px-2 py-1.5 text-[11px] text-ink-300">
            Output <span className="font-mono text-ink-0">{outputW} × {outputH}</span>
            <span className="text-ink-400"> px</span>
          </div>
        </Section>

        <Section title="Generate">
          <div className="space-y-1">
            {SIZE_MODES.map((option) => (
              <label
                key={option.value}
                className="flex cursor-pointer items-start gap-2 rounded px-1 py-1 text-[11px] leading-snug hover:bg-ink-850"
              >
                <input
                  type="radio"
                  name="size-mode"
                  checked={genMode === option.value}
                  onChange={() => onGenModeChange(option.value)}
                  className="mt-0.5 accent-accent-500"
                />
                <span className="min-w-0">
                  <span className="text-ink-300">{option.label}</span>
                  {option.value !== 'custom' ? (
                    <span className="block text-ink-400">{option.hint}</span>
                  ) : null}
                </span>
              </label>
            ))}
          </div>

          {genMode === 'custom' ? (
            <div className="mt-1 ml-6 rounded border border-ink-700 bg-ink-850 p-2">
              <div className="grid grid-cols-2 gap-2">
                <Labeled label="Width">
                  <NumberInput
                    value={genSize.w}
                    min={1}
                    onChange={(value) => onGenSizeChange({ ...genSize, w: Math.round(value) })}
                  />
                </Labeled>
                <Labeled label="Height">
                  <NumberInput
                    value={genSize.h}
                    min={1}
                    onChange={(value) => onGenSizeChange({ ...genSize, h: Math.round(value) })}
                  />
                </Labeled>
              </div>
              <button
                type="button"
                onClick={() => onGenSizeChange({ w: crop.w, h: crop.h })}
                className="mt-2 w-full rounded border border-ink-700 px-2 py-1 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
              >
                Use current page size
              </button>
              <p className="mt-1 text-[10px] leading-snug text-ink-400">
                Crop this page by hand, then capture its size here.
              </p>
            </div>
          ) : null}

          <button
            type="button"
            disabled={busy || customSizeInvalid}
            onClick={onDetectPage}
            className="mt-3 w-full rounded-md bg-accent-500 px-3 py-2 text-xs font-semibold text-on-accent transition hover:bg-accent-400 disabled:opacity-40"
          >
            Generate this page
          </button>

          <div className="mt-4 border-t border-ink-800 pt-3">
            <span className="text-[11px] font-medium uppercase tracking-wide text-ink-400">
              All pages
            </span>
            <div className="mt-2 space-y-1">
              {POLICIES.map((option) => (
                <label
                  key={option.value}
                  className="flex cursor-pointer items-start gap-2 rounded px-1 py-1 text-[11px] leading-snug hover:bg-ink-850"
                >
                  <input
                    type="radio"
                    name="policy"
                    checked={policy === option.value}
                    onChange={() => setPolicy(option.value)}
                    className="mt-0.5 accent-accent-500"
                  />
                  <span>
                    <span className="text-ink-300">{option.label}</span>
                    <span className="block text-ink-400">{option.hint}</span>
                  </span>
                </label>
              ))}
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => onDetectAll(policy)}
              className="mt-2 w-full rounded-md border border-ink-600 bg-ink-800 px-3 py-2 text-xs font-semibold text-ink-300 transition hover:border-ink-400 hover:text-ink-0 disabled:opacity-40"
            >
              Generate all pages
            </button>
          </div>
        </Section>

        <Section title="Output">
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onExportPage}
              className="flex-1 rounded-md border border-ink-600 bg-ink-800 px-2 py-2 text-[11px] font-semibold text-ink-300 hover:border-ink-400 hover:text-ink-0 disabled:opacity-40"
            >
              Export this page
            </button>
            <button
              type="button"
              onClick={onReset}
              className="rounded-md border border-ink-700 px-2 py-2 text-[11px] text-ink-400 hover:text-ink-0"
            >
              Reset
            </button>
          </div>
          <p className="mt-2 text-[11px] leading-snug text-ink-400">
            Writes PNG files into <span className="font-mono">cut/</span> keeping the scan DPI
            {page.dpi ? ` (${Math.round(page.dpi)} DPI)` : ''}.
          </p>
        </Section>
      </div>
    </aside>
  )
}

const SIZE_MODES: { value: SizeMode; label: string; hint: string }[] = [
  { value: 'any', label: 'Any size', hint: 'Keep the detected crop' },
  { value: 'previous', label: 'Fit to previous page', hint: 'Same size as the page before' },
  { value: 'next', label: 'Fit to next page', hint: 'Same size as the page after' },
  { value: 'custom', label: 'Fit to specified size', hint: '' },
]

const POLICIES: { value: SizePolicy; label: string; hint: string }[] = [
  { value: 'individual', label: 'Individual size', hint: 'Every page is cropped to its own detection' },
  { value: 'interior', label: 'Pages 2 – n−1 same size', hint: 'Cover pages stay individual' },
  { value: 'uniform', label: 'All pages same size', hint: 'Covers included' },
]

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-b border-ink-800 px-4 py-3">
      <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-ink-400">{title}</h3>
      {children}
    </section>
  )
}

function Labeled({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[10px] uppercase tracking-wide text-ink-400">{label}</span>
      {children}
    </label>
  )
}

function StatusChip({ status, warning }: { status: string; warning: string | null }) {
  const tone = warning
    ? 'border-amber-500/40 bg-amber-500/10 text-amber-300 light:text-amber-700'
    : status === 'raw'
      ? 'border-ink-600 bg-ink-800 text-ink-400'
      : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300 light:text-emerald-700'
  const label = status === 'raw' ? 'not processed' : status
  return (
    <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${tone}`}>{label}</span>
  )
}

function MiniButton({ children, onClick }: { children: React.ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex-1 rounded border border-ink-700 px-2 py-1 text-[11px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
    >
      {children}
    </button>
  )
}

type NumberInputProps = {
  value: number
  onChange: (value: number) => void
  min?: number
  max?: number
  digits?: number
  className?: string
}

function NumberInput({ value, onChange, min, max, digits = 0, className }: NumberInputProps) {
  // `draft` holds the raw text while editing, so external value changes (nudges,
  // keystrokes in other fields) show up immediately without an effect.
  const [draft, setDraft] = useState<string | null>(null)
  const shown = draft ?? displayNumber(value, digits)

  const commit = () => {
    const parsed = Number(shown)
    if (!Number.isFinite(parsed) || shown.trim() === '') {
      setDraft(null)
      return
    }
    let next = parsed
    if (min !== undefined) next = Math.max(min, next)
    if (max !== undefined) next = Math.min(max, next)
    setDraft(null)
    onChange(next)
  }

  return (
    <input
      value={shown}
      inputMode="decimal"
      onChange={(event) => setDraft(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === 'Enter') (event.target as HTMLInputElement).blur()
        if (event.key === 'Escape') {
          setDraft(null)
          ;(event.target as HTMLInputElement).blur()
        }
      }}
      className={`rounded border border-ink-700 bg-ink-850 px-2 py-1 font-mono text-[12px] text-ink-0 outline-none focus:border-accent-500 ${className ?? 'w-full'}`}
    />
  )
}

function displayNumber(value: number, digits: number) {
  const fixed = digits > 0 ? value.toFixed(digits) : String(Math.round(value))
  return digits > 0 ? fixed.replace(/\.?0+$/, '') : fixed
}
