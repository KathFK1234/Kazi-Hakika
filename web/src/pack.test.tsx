import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'
import { ContextPackButton } from './components/ContextPack'

const PACK = '# My job search\n\nrules and roles'

function stubPack(status = 200, body = PACK) {
  const fetched = vi.fn(async (_path: string) => new Response(body, { status }))
  vi.stubGlobal('fetch', fetched)
  return fetched
}

/** jsdom has no ClipboardItem: the fallback path, unless a test adds one. */
function stubClipboard(clipboard: object) {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: clipboard })
}

describe('context pack button', () => {
  it('copies the pack for one role and says what it holds', async () => {
    const fetched = stubPack()
    const user = userEvent.setup()
    const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue()
    stubClipboard({ writeText })
    render(<ContextPackButton applicationId="a/1" label="Copy" />)
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('includes your notes'))
    expect(writeText).toHaveBeenCalledWith(PACK)
    expect(fetched.mock.calls.map((c) => c[0])).toEqual(['/api/context-pack?application_id=a%2F1'])
  })

  it('hands the browser a promise where it can, so Safari keeps the tap', async () => {
    stubPack()
    const user = userEvent.setup()
    const write = vi.fn<(items: unknown[]) => Promise<void>>().mockResolvedValue()
    stubClipboard({ write })
    vi.stubGlobal('ClipboardItem', class {
      readonly data: Record<string, Promise<Blob>>
      constructor(data: Record<string, Promise<Blob>>) {
        this.data = data
      }
    })
    render(<ContextPackButton label="Copy" />)
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('lists your roles'))
    const item = write.mock.calls[0][0][0] as { data: Record<string, Promise<Blob>> }
    expect(await (await item.data['text/plain']).text()).toBe(PACK)
  })

  it('shows the text to copy by hand when the browser refuses', async () => {
    // A frame can come before React has drawn the box: focus must not hang on it.
    vi.stubGlobal('requestAnimationFrame', (run: FrameRequestCallback) => (run(0), 0))
    stubPack()
    const user = userEvent.setup()
    stubClipboard({ writeText: async () => Promise.reject(new Error('denied')) })
    render(<ContextPackButton label="Copy" />)
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    const box = await screen.findByLabelText('Context pack')
    expect(box).toHaveValue(PACK)
    await waitFor(() => expect(box).toHaveFocus())
  })

  it("says so when the pack can't be made", async () => {
    stubPack(429, JSON.stringify({ detail: 'Too many attempts. Please wait and try again.' }))
    const user = userEvent.setup()
    stubClipboard({ writeText: async () => {} })
    render(<ContextPackButton label="Copy" />)
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many attempts')
  })
})
