import { useEffect } from 'react'
import type { SiteTools } from './tools'

// Not in every browser, nor in TypeScript's own list.
type Saver = Navigator & { connection?: { saveData?: boolean } }

// Safari has no requestIdleCallback.
const LATER = 1500

/** Gets the tools ready once the page has nothing else to do. It only asks our
 *  own server which tools there are: no question, and no word to any AI. Someone
 *  who saves data gets them on touching the chat, not for only looking. */
export function useWarmUp({ warmUp }: SiteTools): void {
  useEffect(() => {
    if (!warmUp || (navigator as Saver).connection?.saveData) return
    const warm = () => {
      if (document.visibilityState === 'visible') warmUp()
    }
    if (!('requestIdleCallback' in window)) {
      const timer = setTimeout(warm, LATER)
      return () => clearTimeout(timer)
    }
    const idle = requestIdleCallback(warm)
    return () => cancelIdleCallback(idle)
  }, [warmUp])
}
