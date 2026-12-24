import { useCallback, useRef } from 'react'

/** Loading something again while an earlier request is on its way: only the
 * newest request's answer is used, so a slower, older one never replaces it.
 * One per thing loaded. */
export function useNewest() {
  const newest = useRef(0)
  return useCallback(<T>(request: Promise<T>, done: (value: T) => void, failed: (error: unknown) => void) => {
    const mine = ++newest.current
    return request.then(
      (value) => {
        if (mine === newest.current) done(value)
      },
      (error: unknown) => {
        if (mine === newest.current) failed(error)
      },
    )
  }, [])
}
