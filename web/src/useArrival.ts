import { useEffect, useState } from 'react'

/** Gives the focus to what has just arrived (by its id), when the button that
 *  asked for it is gone. */
export function useArrival() {
  const [id, setId] = useState<string | null>(null)
  useEffect(() => {
    if (id) document.getElementById(id)?.focus({ preventScroll: true })
  }, [id])
  return setId
}
