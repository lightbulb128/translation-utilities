import { useEffect, useState } from 'react'

/**
 * Minimal history-based routing: the app is a handful of local pages, so a
 * dependency is not worth it. The backend serves index.html for every path.
 */
export function normalizePath(pathname: string) {
  return pathname.replace(/\/+$/, '') || '/'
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
