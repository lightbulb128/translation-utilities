import { useEffect } from 'react'
import { Link } from './components/Link'
import { useRoute } from './lib/router'
import { AlignPage } from './pages/AlignPage'
import { Embed3Page } from './pages/Embed3Page'
import { EmbedPage } from './pages/EmbedPage'
import { HomePage } from './pages/HomePage'
import { OrganizePage } from './pages/OrganizePage'
import { TranslatePage } from './pages/TranslatePage'
import { UploadPage } from './pages/UploadPage'

const TITLES: Record<string, string> = {
  '/': 'Manga Translation',
  '/align': 'Manga Translation · Align & Crop',
  '/translate': 'Manga Translation · Translate',
  '/embed': 'Manga Translation · Embed',
  '/embed3': 'Manga Translation · Embed v3',
  '/organize': 'Manga Translation · Organize',
  '/upload': 'Manga Translation · Upload',
}

export default function App() {
  const path = useRoute()

  useEffect(() => {
    document.title = TITLES[path] ?? 'Manga Translation'
  }, [path])

  if (path === '/') return <HomePage />
  if (path === '/align') return <AlignPage />
  if (path === '/translate') return <TranslatePage />
  if (path === '/embed') return <EmbedPage />
  if (path === '/embed3') return <Embed3Page />
  if (path === '/organize') return <OrganizePage />
  if (path === '/upload') return <UploadPage />
  return <NotFound path={path} />
}

function NotFound({ path }: { path: string }) {
  return (
    <div className="grid h-full place-items-center bg-ink-950 p-8">
      <div className="text-center">
        <p className="font-mono text-[12px] text-ink-600">{path}</p>
        <h1 className="mt-2 text-sm font-semibold text-ink-0">No page at this address</h1>
        <Link
          to="/"
          className="mt-4 inline-block rounded-md border border-ink-700 px-3 py-1.5 text-[12px] text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
        >
          Back to the index
        </Link>
      </div>
    </div>
  )
}
