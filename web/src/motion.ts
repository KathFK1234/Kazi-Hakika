import { useEffect, type RefObject } from 'react'

/** Moves an element with the browser's own animation, for what styles can't
 *  know, such as where something was before. Not for people who ask for less
 *  motion. Durations and curves are the ones in styles.css. */
export function move(element: Element | null | undefined, frames: Keyframe[]) {
  if (!element?.animate || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  const style = getComputedStyle(document.documentElement)
  // The build writes 220ms as .22s.
  const soft = style.getPropertyValue('--soft').trim()
  element.animate(frames, {
    duration: parseFloat(soft) * (soft.endsWith('ms') ? 1 : 1000) || 220,
    easing: style.getPropertyValue('--ease').trim() || 'ease-out',
  })
}

/** Marks each child the first time it is scrolled to, so that it can come in
 *  (`.arrived` in styles.css). Nothing is ever hidden while it waits: without
 *  this, or before it runs, everything is simply there. */
export function useArrivals(parent: RefObject<HTMLElement | null>, selector: string) {
  useEffect(() => {
    if (!parent.current || typeof IntersectionObserver === 'undefined') return
    const parts = parent.current.querySelectorAll(selector)
    const first = new Set<Element>(parts)
    const watch = new IntersectionObserver((entries) => {
      for (const { target, isIntersecting } of entries) {
        const opening = first.delete(target)
        if (!isIntersecting) continue
        // What the page opens with came in with the page.
        if (!opening) target.classList.add('arrived')
        watch.unobserve(target)
      }
    })
    parts.forEach((part) => watch.observe(part))
    return () => watch.disconnect()
  }, [parent, selector])
}
