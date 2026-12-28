import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import theme from '../public/theme.js?raw'
import { AppRoutes } from './App'
import { AuthProvider } from './auth'
import { PANE_KEY } from './pane'
import { app, ME, META, mockApi } from './test/mockApi'

const root = document.documentElement
afterEach(() => {
  localStorage.clear()
  delete root.dataset.pane
})

function open(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}
const signedOut = () => ({ status: 401, body: { detail: 'Please sign in.' } })
const runBeforePaint = () => new Function(theme)()

describe('the left pane', () => {
  it('folds to icons that keep their names, says so, and remembers', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    const page = open('/privacy')
    const fold = await screen.findByRole('button', { name: 'Side menu' })
    expect(fold).toHaveAttribute('aria-expanded', 'true')
    fold.focus()
    await userEvent.keyboard('{Enter}')
    expect(fold).toHaveAttribute('aria-expanded', 'false')
    expect(fold).toHaveFocus()
    expect(root.dataset.pane).toBe('slim')
    for (const name of ['Home', 'Applications', 'Board', 'Check a job']) {
      expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name })).toBeInTheDocument()
    }
    expect(screen.getByRole('link', { name: `Profile: ${ME.handle}` })).toHaveAttribute('href', '/profile')

    // The next visit starts folded, before anything is drawn.
    page.unmount()
    delete root.dataset.pane
    runBeforePaint()
    expect(root.dataset.pane).toBe('slim')
    open('/privacy')
    expect(await screen.findByRole('button', { name: 'Side menu' })).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(screen.getByRole('button', { name: 'Side menu' }))
    expect(root.dataset.pane).toBeUndefined()
    expect(localStorage.getItem(PANE_KEY)).toBeNull()
  })

  it('still folds when storage is blocked', async () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    open('/privacy')
    await userEvent.click(await screen.findByRole('button', { name: 'Side menu' }))
    expect(root.dataset.pane).toBe('slim')
  })

  it('puts a label away with Escape until the pointer moves on', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    open('/privacy')
    const board = await screen.findByRole('link', { name: 'Board' })
    const pane = board.closest('header')
    board.focus()
    await userEvent.keyboard('{Escape}')
    expect(pane).toHaveAttribute('data-hushed', 'true')
    expect(board).toHaveFocus()
    await userEvent.tab()
    expect(pane).toHaveAttribute('data-hushed', 'false')
  })
})

describe('the frame', () => {
  it('gives a visitor a bar, never the pane', async () => {
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': signedOut })
    open('/privacy')
    expect(await screen.findByRole('link', { name: 'Create account' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Side menu' })).toBeNull()
  })

  it('shows neither until it knows who is here', async () => {
    let answer: () => void = () => {}
    const held = new Promise<void>((done) => (answer = done))
    mockApi({ 'GET /api/meta': META, 'GET /api/auth/me': ME })
    const real = globalThis.fetch
    vi.stubGlobal('fetch', async (...args: Parameters<typeof fetch>) => {
      if (String(args[0]).includes('/api/auth/me')) await held
      return real(...args)
    })
    const { container } = open('/privacy')
    const frame = container.querySelector('.shell')
    expect(frame).toHaveAttribute('data-frame', 'wait')
    expect(container.querySelector('header')).toBeNull()
    answer()
    await waitFor(() => expect(frame).toHaveAttribute('data-frame', 'pane'))
  })
})

describe('what is folded away', () => {
  it('opens by itself when the mistake is in there', async () => {
    const role = app()
    mockApi({
      'GET /api/meta': META,
      'GET /api/auth/me': ME,
      [`GET /api/applications/${role.id}`]: { ...role, events: [] },
      [`PATCH /api/applications/${role.id}`]: () => ({
        status: 422,
        body: { detail: [{ loc: ['body', 'job_url'], msg: 'Value error, Use a full http(s) link.' }] },
      }),
    })
    open(`/applications/${role.id}`)
    const folded = (await screen.findByText('Title, company and link')).closest('details')
    expect(folded).not.toHaveAttribute('open')
    await userEvent.type(screen.getByLabelText('Notes'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(folded).toHaveAttribute('open'))
  })
})
