// The left pane, wide or as a slim row of icons; the choice is kept on this
// device only. public/theme.js applies it before first paint, so nothing jumps:
// keep PANE_KEY and the attribute in step with it.

export const PANE_KEY = 'kh-pane'

export const isSlim = (): boolean => document.documentElement.dataset.pane === 'slim'

/** Apply now and remember it; still applies for this visit if storage is blocked. */
export function setSlim(slim: boolean): void {
  if (slim) document.documentElement.dataset.pane = 'slim'
  else delete document.documentElement.dataset.pane
  try {
    if (slim) window.localStorage.setItem(PANE_KEY, 'slim')
    else window.localStorage.removeItem(PANE_KEY)
  } catch {
    // Private mode or blocked storage: the choice lasts until the page closes.
  }
}
