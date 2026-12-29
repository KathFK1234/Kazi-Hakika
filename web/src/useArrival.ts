import { useEffect, useState } from 'react'

/** Gives the focus to what has just arrived (by its id), when the button that
 *  asked for it is gone. */
export function useArrival() {
  // A new object each time: the same one can arrive again, after another search.
  const [arrived, setArrived] = useState<{ id?: string } | null>(null)
  useEffect(() => {
    if (arrived?.id) document.getElementById(arrived.id)?.focus({ preventScroll: true })
  }, [arrived])
  return (id?: string) => setArrived({ id })
}
