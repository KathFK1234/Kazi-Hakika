import { act, renderHook } from '@testing-library/react'
import { vi } from 'vitest'
import { useSettled } from './useSettled'

const pass = (ms: number) => act(() => vi.advanceTimersByTime(ms))

describe('useSettled', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it.each([
    ['the window regains focus', () => window.dispatchEvent(new Event('focus'))],
    ['the tab comes back into view', () => document.dispatchEvent(new Event('visibilitychange'))],
  ])('waits again when %s', (_, back) => {
    const { result } = renderHook(() => useSettled())
    expect(result.current).toBe(false)
    pass(800)
    expect(result.current).toBe(true)
    act(() => void back())
    expect(result.current).toBe(false)
    pass(799)
    expect(result.current).toBe(false)
    pass(1)
    expect(result.current).toBe(true)
  })
})
