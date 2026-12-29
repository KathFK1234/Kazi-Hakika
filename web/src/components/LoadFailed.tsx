import { useLayoutEffect, useRef } from 'react'
import { FormError } from './Field'

/** What was asked for didn't come: says why, and asks again. It stays until
 *  there is an answer, and then hands its focus to the page. */
export function LoadFailed({ message, onRetry }: { message: string; onRetry: () => void }) {
  const box = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const it = box.current
    return () => {
      if (it?.contains(document.activeElement)) document.getElementById('main')?.focus({ preventScroll: true })
    }
  }, [])
  return (
    <div ref={box}>
      <FormError message={message} />
      <button type="button" onClick={onRetry}>
        Try again
      </button>
    </div>
  )
}
