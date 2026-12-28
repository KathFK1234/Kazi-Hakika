import { act, waitFor } from '@testing-library/react'

/** Holds back the answer to request number `slow` (1 is the first) until
 * `late` is called; the others are answered at once with `now()`. */
export function heldBack(slow: number, now: () => unknown = () => null) {
  let asked = 0
  let release: (body: unknown) => void = () => {}
  const held = new Promise((resolve) => (release = resolve))
  return {
    answer: () => (++asked === slow ? held : Promise.resolve(now())),
    asked: () => asked,
    /** The page can be on screen a moment before it asks: without the wait,
     * the answer would arrive after act() and the test look too early. */
    late: async (body: unknown) => {
      await waitFor(() => {
        if (asked < slow) throw new Error(`request ${slow} was never made`)
      })
      await act(async () => release(body))
    },
  }
}
