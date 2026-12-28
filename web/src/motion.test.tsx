import { act, render, screen } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { Loading } from './components/Loading'
import { move, useArrivals } from './motion'

afterEach(() => vi.unstubAllGlobals())

const less = (matches: boolean) => vi.stubGlobal('matchMedia', () => ({ matches }))

it('moves nothing for people who ask for less motion, nor where the browser cannot', () => {
  const element = document.createElement('div')
  expect(() => move(element, [])).not.toThrow()
  const animate = vi.fn()
  element.animate = animate
  less(true)
  move(element, [])
  expect(animate).not.toHaveBeenCalled()
  less(false)
  move(element, [{ opacity: 0 }])
  expect(animate).toHaveBeenCalledOnce()
})

function Page() {
  const page = useRef<HTMLDivElement>(null)
  useArrivals(page, 'p')
  return (
    <div ref={page}>
      <p>First</p>
      <p>Below</p>
    </div>
  )
}

it('brings a part in once, when it is reached, and never what the page opens with', () => {
  let tell: (entries: { target: Element; isIntersecting: boolean }[]) => void = () => {}
  const unobserve = vi.fn()
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      constructor(callback: typeof tell) {
        tell = callback
      }
      observe() {}
      disconnect() {}
      unobserve = unobserve
    },
  )
  render(<Page />)
  const [first, below] = [screen.getByText('First'), screen.getByText('Below')]
  act(() =>
    tell([
      { target: first, isIntersecting: true },
      { target: below, isIntersecting: false },
    ]),
  )
  expect(first).not.toHaveClass('arrived')
  expect(below).not.toHaveClass('arrived')
  act(() => tell([{ target: below, isIntersecting: true }]))
  expect(below).toHaveClass('arrived')
  // Not again on the way back up.
  expect(unobserve.mock.calls.map(([part]) => part)).toEqual([first, below])
})

it('shows every part where the browser cannot tell what is in view', () => {
  vi.stubGlobal('IntersectionObserver', undefined)
  render(<Page />)
  expect(screen.getByText('Below')).toBeVisible()
})

it('says in words that something is loading', () => {
  render(<Loading>Drawing…</Loading>)
  expect(screen.getByText('Drawing…').closest('[aria-busy]')).toHaveAttribute('aria-busy', 'true')
})
