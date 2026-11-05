import { create } from 'zustand'

export type Theme = 'dark' | 'light'

const STORAGE_KEY = 'translation-utilities:theme'

function readStoredTheme(): Theme {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
}

export type CanvasPalette = {
  bg: string
  page: string
  frame: string
  mask: string
  accent: string
  accentSoft: string
  accentFaint: string
  anchor: string
  warn: string
  warnSoft: string
  danger: string
  cursor: string
  halo: string
}

const FALLBACK: CanvasPalette = {
  bg: '#0a0c10',
  page: '#ffffff',
  frame: '#222936',
  mask: '#05070b',
  accent: '#56b8ff',
  accentSoft: 'rgba(86, 184, 255, 0.12)',
  accentFaint: 'rgba(86, 184, 255, 0.05)',
  anchor: '#0e1116',
  warn: '#ffb020',
  warnSoft: 'rgba(255, 176, 32, 0.12)',
  danger: '#ff6b6b',
  cursor: '#ffffff',
  halo: '#05070b',
}

/** Konva colors live in CSS as `--canvas-*`; resolve them for the active theme. */
function readCanvasPalette(): CanvasPalette {
  const styles = getComputedStyle(document.documentElement)
  const read = (name: string, fallback: string) => styles.getPropertyValue(name).trim() || fallback
  return {
    bg: read('--canvas-bg', FALLBACK.bg),
    page: read('--canvas-page', FALLBACK.page),
    frame: read('--canvas-frame', FALLBACK.frame),
    mask: read('--canvas-mask', FALLBACK.mask),
    accent: read('--canvas-accent', FALLBACK.accent),
    accentSoft: read('--canvas-accent-soft', FALLBACK.accentSoft),
    accentFaint: read('--canvas-accent-faint', FALLBACK.accentFaint),
    anchor: read('--canvas-anchor', FALLBACK.anchor),
    warn: read('--canvas-warn', FALLBACK.warn),
    warnSoft: read('--canvas-warn-soft', FALLBACK.warnSoft),
    danger: read('--canvas-danger', FALLBACK.danger),
    cursor: read('--canvas-cursor', FALLBACK.cursor),
    halo: read('--canvas-halo', FALLBACK.halo),
  }
}

const initialTheme = readStoredTheme()
applyTheme(initialTheme)

type ThemeStore = {
  theme: Theme
  palette: CanvasPalette
  setTheme: (theme: Theme) => void
  toggle: () => void
}

export const useTheme = create<ThemeStore>((set, get) => ({
  theme: initialTheme,
  palette: readCanvasPalette(),

  setTheme: (theme) => {
    applyTheme(theme)
    try {
      window.localStorage.setItem(STORAGE_KEY, theme)
    } catch {
      // Private-mode storage failures must not break the toggle.
    }
    set({ theme, palette: readCanvasPalette() })
  },

  toggle: () => get().setTheme(get().theme === 'dark' ? 'light' : 'dark'),
}))

/** Colors for Konva shapes; updates when the theme changes. */
export function useCanvasPalette(): CanvasPalette {
  return useTheme((state) => state.palette)
}
