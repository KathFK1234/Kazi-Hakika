import { renderHook } from '@testing-library/react'
import { StrictMode } from 'react'
import type { SiteTools } from './tools'
import { useWarmUp } from './useWarmUp'

const page = (strict = false) => {
  const warmUp = vi.fn()
  const tools = { warmUp } as unknown as SiteTools
  const { unmount } = renderHook(() => useWarmUp(tools), strict ? { wrapper: StrictMode } : {})
  return { warmUp, unmount }
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

it('gets the tools ready a little after the page, once', () => {
  const { warmUp } = page(true)
  expect(warmUp).not.toHaveBeenCalled()
  vi.advanceTimersByTime(60_000)
  expect(warmUp).toHaveBeenCalledTimes(1)
})

it('not on a page that was left before', () => {
  const { warmUp, unmount } = page()
  unmount()
  vi.advanceTimersByTime(60_000)
  expect(warmUp).not.toHaveBeenCalled()
})

it('not in a tab nobody looks at', () => {
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
  const { warmUp } = page()
  vi.advanceTimersByTime(60_000)
  expect(warmUp).not.toHaveBeenCalled()
})

it('not for someone who saves data', () => {
  vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { connection: { saveData: true } }))
  const { warmUp } = page()
  vi.advanceTimersByTime(60_000)
  expect(warmUp).not.toHaveBeenCalled()
  vi.unstubAllGlobals()
})

it('when the browser says that it is idle, if it can', () => {
  const idle = vi.fn<(run: () => void) => number>(() => 7)
  const cancel = vi.fn()
  vi.stubGlobal('requestIdleCallback', idle)
  vi.stubGlobal('cancelIdleCallback', cancel)
  const { warmUp, unmount } = page()
  expect(warmUp).not.toHaveBeenCalled()
  idle.mock.calls[0][0]()
  expect(warmUp).toHaveBeenCalledTimes(1)
  unmount()
  expect(cancel).toHaveBeenCalledWith(7)
  vi.unstubAllGlobals()
})
