import type { MouseEvent, ReactNode } from 'react'
import { navigate } from '../lib/router'

type Props = {
  to: string
  className?: string
  title?: string
  ariaLabel?: string
  children: ReactNode
}

export function Link({ to, className, title, ariaLabel, children }: Props) {
  const onClick = (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return
    event.preventDefault()
    navigate(to)
  }
  return (
    <a
      href={to}
      onClick={onClick}
      className={className}
      title={title}
      aria-label={ariaLabel}
    >
      {children}
    </a>
  )
}
