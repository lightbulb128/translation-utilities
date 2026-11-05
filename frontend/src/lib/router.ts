import { useEffect, useState } from 'react'

/**
 * Minimal history-based routing: the app is a handful of local pages, so a
 * dependency is not worth it. The backend serves index.html for every path.
 */
export function normalizePath(pathname: string) {
  return pathname.replace(/\/+$/, '') || '/'
}

export function getPageIdFromUrl() {
  return new URLSearchParams(window.location.search).get('page')
}

export function setPageIdInUrl(pageId: string | null) {
  const url = new URL(window.location.href)
  if (pageId) url.searchParams.set('page', pageId)
  else url.searchParams.delete('page')
  if (url.href !== window.location.href) {
    window.history.replaceState(window.history.state, '', url)
  }
}

export function resolvePageIdFromUrl(pages: readonly { id: string }[]) {
  const requested = getPageIdFromUrl()
  return requested && pages.some((page) => page.id === requested) ? requested : (pages[0]?.id ?? null)
}

export function useRoute() {
  const [path, setPath] = useState(() => normalizePath(window.location.pathname))

  useEffect(() => {
    const onPop = () => setPath(normalizePath(window.location.pathname))
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  return path
}

export function navigate(to: string) {
  if (window.location.pathname === to) return
  window.history.pushState({}, '', to)
  window.dispatchEvent(new PopStateEvent('popstate'))
}
