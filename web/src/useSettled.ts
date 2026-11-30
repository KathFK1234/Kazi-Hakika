import { useEffect, useState } from 'react'

const SETTLE_MS = 800

/** False until the page has been in view and in focus for a moment, and again
 *  whenever focus returns: a click aimed at something else (a page that was
 *  swapped for this one mid double-click) can't land on "Allow". */
export function useSettled(): boolean {
  const [settled, setSettled] = useState(false)
  useEffect(() => {
    let timer = 0
    function restart() {
      window.clearTimeout(timer)
      setSettled(false)
      timer = window.setTimeout(() => setSettled(true), SETTLE_MS)
    }
    timer = window.setTimeout(() => setSettled(true), SETTLE_MS)
    window.addEventListener('focus', restart)
    document.addEventListener('visibilitychange', restart)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('focus', restart)
      document.removeEventListener('visibilitychange', restart)
    }
  }, [])
  return settled
}
