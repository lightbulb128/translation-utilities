import { useRef, useState } from 'react'

type Props = {
  value: number
  onChange: (value: number) => void
  min?: number
  max?: number
  /** Round to whole numbers (pixel sizes, positions, angles). */
  integer?: boolean
  disabled?: boolean
  className?: string
  title?: string
  ariaLabel?: string
}

function format(value: number, integer: boolean): string {
  if (!Number.isFinite(value)) return ''
  return String(integer ? Math.round(value) : Math.round(value * 1000) / 1000)
}

/**
 * Numeric field that keeps what the user typed while they type and only applies
 * it on Enter or when the field loses focus (Escape reverts).
 *
 * A controlled field that clamps (or even just applies) on every keystroke is
 * unusable: a min-4 size turns `12` into `42`, and any apply can re-render or
 * briefly disable the input mid-entry. The draft stays local, so the text is
 * never rewritten while typing.
 */
export function Embed3NumberInput({
  value,
  onChange,
  min,
  max,
  integer = false,
  disabled,
  className,
  title,
  ariaLabel,
}: Props) {
  const [draft, setDraft] = useState<string | null>(null)
  const skipCommit = useRef(false)
  const initial = useRef<string | null>(null)

  const clamp = (next: number) => {
    let out = integer ? Math.round(next) : next
    if (typeof min === 'number') out = Math.max(min, out)
    if (typeof max === 'number') out = Math.min(max, out)
    return out
  }

  const parse = (raw: string): number | null => {
    const trimmed = raw.trim()
    // Partial input like "", "-", "." or "1." must not be committed yet.
    if (!/^-?\d*(\.\d*)?$/.test(trimmed) || trimmed === '' || trimmed === '-' || trimmed === '.') {
      return null
    }
    const parsed = Number(trimmed)
    return Number.isFinite(parsed) ? parsed : null
  }

  // Commit from the raw DOM value so it works even when no change event was seen.
  const commit = (raw: string) => {
    if (raw !== initial.current) {
      const parsed = parse(raw)
      if (parsed !== null) {
        const next = clamp(parsed)
        if (next !== value) onChange(next)
      }
    }
    setDraft(null)
  }

  return (
    <input
      type="text"
      inputMode={integer ? 'numeric' : 'decimal'}
      value={draft ?? format(value, integer)}
      disabled={disabled}
      title={title}
      aria-label={ariaLabel}
      onFocus={(event) => {
        const text = format(value, integer)
        initial.current = text
        setDraft(text)
        event.currentTarget.select()
      }}
      onChange={(event) => {
        // Only the draft moves; the value is applied on Enter or blur.
        setDraft(event.target.value)
      }}
      onBlur={(event) => {
        if (skipCommit.current) {
          skipCommit.current = false
          setDraft(null)
          return
        }
        commit(event.currentTarget.value)
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          commit(event.currentTarget.value)
          skipCommit.current = true
          event.currentTarget.blur()
        } else if (event.key === 'Escape') {
          event.preventDefault()
          skipCommit.current = true
          event.currentTarget.blur()
        }
      }}
      className={className}
    />
  )
}
