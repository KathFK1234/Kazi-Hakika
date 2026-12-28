import { useEffect, type RefObject } from 'react'

/** AI Connect 0.1.27 shows its invitation to sign in as soon as the last free
 *  answer is counted, which is while that answer is still being written, and
 *  then scrolls to the card's foot, which on a phone puts the answer out of
 *  sight. Until the answer is there `data-answering` hides the card (ask.css);
 *  then it comes in under the answer, which stays in view.
 *  This, its styles and its test can go once AI Connect waits by itself. */
export function useCardAfterAnswer(chat: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const box = chat.current
    if (!box) return
    let later: number | undefined

    function show() {
      if (!box) return
      delete box.dataset.answering
      const log = box.querySelector('.aic-log')
      const card = log?.querySelector('.aic-invite')
      const answer = log?.querySelector('.aic-turn:last-of-type')?.getBoundingClientRect()
      if (!log || !card || !answer) return
      const { top, bottom } = log.getBoundingClientRect()
      // Someone who has scrolled up to read is left where they are.
      if (answer.bottom > bottom + 40) return
      // Down to the card, but never past the start of the question, or past
      // the last half window of an answer longer than that.
      const down = Math.min(
        card.getBoundingClientRect().bottom + 12 - bottom,
        Math.max(answer.top - top, answer.bottom - (top + bottom) / 2),
      )
      const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      if (down > 0) log.scrollBy({ top: down, behavior: calm ? 'auto' : 'smooth' })
    }

    const watch = new MutationObserver(() => {
      window.clearTimeout(later)
      if (box.querySelector('.aic-log[aria-busy="true"]')) box.dataset.answering = ''
      // After AI Connect's own scroll to the end of the answer.
      else later = window.setTimeout(show, 60)
    })
    watch.observe(box, { subtree: true, attributes: true, attributeFilter: ['aria-busy'] })
    return () => {
      watch.disconnect()
      window.clearTimeout(later)
    }
  }, [chat])
}
