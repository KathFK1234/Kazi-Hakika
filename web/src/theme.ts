import { useSyncExternalStore } from 'react'

// Light/dark choice. 'system' follows the device; the choice is kept on this
// device only. public/theme.js applies a saved choice before first paint, so
// keep THEME_KEY and the attribute in step with it.

export type Theme = 'system' | 'light' | 'dark'
export const THEME_KEY = 'kh-theme'

/** The saved choice, or 'system' when there is none or storage is blocked. */
export function readTheme(): Theme {
  try {
    const saved = window.localStorage.getItem(THEME_KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    return 'system'
  }
}

export function applyTheme(theme: Theme): void {
  const root = document.documentElement
  if (theme === 'system') delete root.dataset.theme
  else root.dataset.theme = theme
  listeners.forEach((tell) => tell())
}

/** Apply now and remember it; still applies for this visit if storage is blocked. */
export function setTheme(theme: Theme): void {
  applyTheme(theme)
  try {
    if (theme === 'system') window.localStorage.removeItem(THEME_KEY)
    else window.localStorage.setItem(THEME_KEY, theme)
  } catch {
    // Private mode or blocked storage: the choice lasts until the page closes.
  }
}

const listeners = new Set<() => void>()
const device = () => window.matchMedia?.('(prefers-color-scheme: dark)')

function subscribe(tell: () => void) {
  listeners.add(tell)
  const dark = device()
  dark?.addEventListener('change', tell)
  return () => {
    listeners.delete(tell)
    dark?.removeEventListener('change', tell)
  }
}

/** What is chosen for this page: what <html> says, as storage may be blocked. */
const chosen = (): Theme => (document.documentElement.dataset.theme as Theme | undefined) ?? 'system'
const isDark = () => (chosen() === 'system' ? (device()?.matches ?? false) : chosen() === 'dark')

export const useTheme = () => useSyncExternalStore(subscribe, chosen)
/** Whether the page is dark now, by choice or because the device is. */
export const useDark = () => useSyncExternalStore(subscribe, isDark)
