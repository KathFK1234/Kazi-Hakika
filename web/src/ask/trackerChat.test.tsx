import { act, render, screen } from '@testing-library/react'
import { toolError } from '@tensorpass/aiconnect'
import { MemoryRouter } from 'react-router'
import type { ChatTurn } from '@tensorpass/aiconnect-react'
import { vi } from 'vitest'
import { AppRoutes } from '../App'
import { AuthProvider } from '../auth'
import { formatDate } from '../dates'
import { app, META, mockApi, ME } from '../test/mockApi'
import { ChangeCard } from './ChangeCard'
import { LinkBook } from './linkBook'
import { PROMPT, UNSURE } from './prompt'
import { Results } from './Results'
import { asPerson, TRACKER_ENDPOINT } from './tools'
import { APPROVAL, TRACKER_AI, TRACKER_LABELS, TRACKER_PROMPT } from './trackerChat'

const change = (name: string, args: Record<string, unknown>) =>
  render(<ChangeCard call={{ id: 'c1', name, arguments: args }} />)

it('both chats are told what to do instead of guessing, and the tracker to change nothing', () => {
  expect(PROMPT).toContain(UNSURE)
  expect(TRACKER_PROMPT).toContain(`${UNSURE}\n- Their tracker: if it isn't clear which role or what to change, change nothing and ask.`)
})

describe('where tracker data may go', () => {
  it('never to the free answers', () => {
    expect(TRACKER_AI.freeAnswers).toBe(false)
  })

  it("to our server as the site's own pages send it, in the name of who began the chat", async () => {
    const calls = mockApi({ [`POST ${TRACKER_ENDPOINT}`]: {} })
    const send = asPerson('csrf-1', () => {})
    await send(TRACKER_ENDPOINT, { method: 'POST', body: '{}', headers: { accept: 'application/json' } })
    const sent = new Headers(calls[0].headers)
    expect([sent.get('x-csrf-token'), sent.get('accept')]).toEqual(['csrf-1', 'application/json'])
    expect(vi.mocked(fetch).mock.calls[0][1]?.credentials).toBe('same-origin')
  })

  it("and a check may open a link from the person's own tracker", () => {
    const book = new LinkBook()
    const url = 'https://jobs.acme.example/roles/1'
    book.readResult('get_application', {}, JSON.stringify({ application: { job_url: url } }))
    book.readResult('list_applications', {}, JSON.stringify({ applications: [{ job_url: null }, { job_url: `${url}2` }] }))
    expect([book.known(url), book.known(`${url}2`), book.known(`${url}3`)]).toEqual([url, `${url}2`, null])
    // A link in a change is known once the change is made, not when it is only asked for.
    for (const [tool, link] of [['add_application', `${url}4`], ['update_application', `${url}5`]]) {
      book.readResult(tool, { job_url: link }, toolError('declined'))
      expect(book.known(link)).toBeNull()
      book.readResult(tool, { job_url: link }, JSON.stringify({ application: { job_url: link } }))
      expect(book.known(link)).toBe(link)
    }
  })
})

it('both changes always ask, whatever the mode', () => {
  expect(APPROVAL.mode).toBe('ask')
  const asks = APPROVAL.rules?.filter((r) => r.effect === 'ask' && !r.when).map((r) => r.tool)
  expect(asks).toEqual(['add_application', 'update_application'])
  expect(Object.keys(TRACKER_LABELS)).toHaveLength(7)
  expect(TRACKER_PROMPT).toMatch(/Never put them, or anything else from the tracker, into a board search or a job check/)
})

describe('the approval card', () => {
  it('shows every field, the old value and the new', async () => {
    mockApi({ 'GET /api/applications/a1': { ...app({ stage: 'saved', deadline: '2027-01-10', notes: 'Old' }), events: [] } })
    change('update_application', { application_id: 'a1', stage: 'applied', deadline: null, notes: 'New', salary_note: '', extra: 'x' })
    expect(screen.getByText('Looking up the role…')).toBeInTheDocument()
    expect(await screen.findByText('Backend Engineer')).toBeInTheDocument()
    const shown = document.body.textContent
    expect(shown).toMatch(/Stage.*Now: Saved.*After: Applied/)
    expect(shown).toMatch(/Deadline.*Now: .*2027.*After: nothing/)
    expect(shown).toMatch(/Pay.*nothing \(no change\)/)
    expect(shown).toMatch(/Notes.*Now: Old.*After: New/)
    expect(shown).toMatch(/extra.*After: x/)
    expect(shown).toContain('This replaces all your notes')
    expect(shown).toContain('This removes the deadline that you saved.')
    expect(shown).not.toContain('This removes the pay')
    expect(shown).toContain('Also sets the date you applied to today.')
  })

  const TODAY = 'Also sets the date you applied to today.'
  const LINK = 'https://jobs.acme.example/roles/1'

  it('shows the applied date and the link, old and new', async () => {
    mockApi({ 'GET /api/applications/a1': { ...app({ stage: 'saved', applied_on: '2026-01-05', job_url: LINK }), events: [] } })
    change('update_application', { application_id: 'a1', stage: 'applied', applied_on: '2026-02-02', job_url: `${LINK}\u200b?x=1` })
    await screen.findByText('Backend Engineer')
    const shown = document.body.textContent
    expect(shown).toContain(`Applied onNow: ${formatDate('2026-01-05')}After: ${formatDate('2026-02-02')}`)
    expect(shown).not.toContain('2026-02-02')
    expect(shown).toContain(`Job linkNow: ${LINK}After: ${LINK}[U+200B]?x=1`)
    expect(shown).not.toMatch(/Also sets|This removes|in the future/)
  })

  it('says when either would be wiped, and never promises today then', async () => {
    mockApi({ 'GET /api/applications/a1': { ...app({ stage: 'saved', applied_on: '2026-01-05', job_url: LINK }), events: [] } })
    change('update_application', { application_id: 'a1', applied_on: null, job_url: null })
    await screen.findByText('Backend Engineer')
    expect(screen.getByText('This removes the date you applied that you saved.')).toBeInTheDocument()
    expect(screen.getByText('This removes the job link that you saved.')).toBeInTheDocument()
  })

  it.each([
    ['left out', {}, true],
    ['null, which leaves it empty', { applied_on: null }, false],
    ['given', { applied_on: '2026-02-02' }, false],
  ])('moving to applied, the date %s: today is promised only if it is set', async (_, sent, promised) => {
    mockApi({ 'GET /api/applications/a1': { ...app({ stage: 'saved', applied_on: null }), events: [] } })
    change('update_application', { application_id: 'a1', stage: 'applied', ...sent })
    await screen.findByText('Backend Engineer')
    expect(screen.queryByText(TODAY) !== null).toBe(promised)
  })

  it.each([
    ['left out', {}, true],
    ['null', { applied_on: null }, true],
    ['given', { applied_on: '2026-02-02' }, false],
  ])('adding as applied, the date %s', (_, sent, promised) => {
    change('add_application', { role_title: 'Nurse', company_name: 'Afya', stage: 'applied', ...sent })
    expect(screen.queryByText(TODAY) !== null).toBe(promised)
    expect(document.body.textContent?.includes(`Applied on${formatDate('2026-02-02')}`)).toBe(!promised)
  })

  it("warns about a date in the future, by Kenya's day", () => {
    vi.useFakeTimers({ now: new Date('2026-12-29T22:30:00Z') })
    try {
      const add = { role_title: 'Nurse', company_name: 'Afya' }
      change('add_application', { ...add, applied_on: '2026-12-30' })
      expect(screen.queryByRole('alert')).toBeNull()
      change('add_application', { ...add, applied_on: '2026-12-31' })
      expect(screen.getByRole('alert')).toHaveTextContent('in the future, so this change will be refused')
    } finally {
      vi.useRealTimers()
    }
  })

  it('looks again when the person comes back from another tab', async () => {
    let notes = 'Old'
    mockApi({ 'GET /api/applications/a1': () => ({ body: { ...app({ notes }), events: [] } }) })
    change('update_application', { application_id: 'a1', notes: 'New' })
    expect(await screen.findByText('Backend Engineer')).toBeInTheDocument()
    notes = 'Written meanwhile'
    act(() => void document.dispatchEvent(new Event('visibilitychange')))
    expect(screen.getByText('Looking up the role…')).toBeInTheDocument()
    expect(await screen.findByText('Written meanwhile')).toBeInTheDocument()
  })

  it('shows what would hide words', () => {
    change('add_application', { role_title: 'Nurse\u202e\u200b', company_name: 'Afya 👩🏾‍⚕️', notes: 'a\u2066b' })
    expect(document.body.textContent).toBe('RoleNurse[U+202E][U+200B]CompanyAfya 👩🏾‍⚕️StageSavedNotesa[U+2066]b')
  })

  it("says so when the role isn't there", async () => {
    mockApi({})
    change('update_application', { application_id: 'nope', stage: 'offer' })
    expect(await screen.findByRole('alert')).toHaveTextContent("couldn't find this role")
  })

  it('shows a new role with the stage it starts at', () => {
    change('add_application', { role_title: 'Nurse', company_name: 'Afya', notes: '' })
    expect(document.body.textContent).toBe('RoleNurseCompanyAfyaStageSaved')
  })
})

describe('a call whose answer is lost', () => {
  const post = { method: 'POST', body: '{}' }
  const lost = () => Promise.reject(new TypeError('Failed to fetch'))
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('is sent again as it was, with the key it carries', async () => {
    const cut = () => Promise.resolve(new Response(new ReadableStream({ start: (c) => c.error(new TypeError('cut')) })))
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('ok'))).mockImplementationOnce(lost).mockImplementationOnce(cut))
    const answer = asPerson('t', () => {})('/x', post)
    await vi.advanceTimersByTimeAsync(5000)
    expect(await (await answer).text()).toBe('ok')
    expect(vi.mocked(fetch).mock.calls.map(([, init]) => init?.body)).toEqual(['{}', '{}', '{}'])
  })

  it('gives up after three tries, and at once when stopped', async () => {
    vi.stubGlobal('fetch', vi.fn(lost))
    const send = asPerson('t', () => {})
    const failed = expect(send('/x', post)).rejects.toThrow('Failed to fetch')
    await vi.advanceTimersByTimeAsync(5000)
    await failed
    expect(fetch).toHaveBeenCalledTimes(3)
    const stop = new AbortController()
    const stopped = expect(send('/x', { ...post, signal: stop.signal })).rejects.toThrow()
    stop.abort()
    await vi.advanceTimersByTimeAsync(5000)
    await stopped
    expect(fetch).toHaveBeenCalledTimes(4)
  })

  it.each([[401, 1], [403, 1], [200, 0], [503, 0]])('a %i says %i time(s) that the sign-in is over', async (status, times) => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{}', { status }))))
    const refused = vi.fn()
    expect((await asPerson('t', refused)('/x', post)).status).toBe(status)
    expect(refused).toHaveBeenCalledTimes(times)
  })
})

it.each([
  ['without its own switch', { assistant: true }, false],
  ['with it', { assistant: true, assistant_tracker: true }, true],
])('the page is there only %s', async (_, on, there) => {
  mockApi({ 'GET /api/auth/me': ME, 'GET /api/meta': { ...META, features: { dira: false, connector: false, ...on } } })
  render(
    <MemoryRouter initialEntries={['/ask/tracker']}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  const name = there ? 'Ask about my applications' : 'Page not found'
  expect(await screen.findByRole('heading', { level: 1, name })).toBeInTheDocument()
})

describe('an answer without a word', () => {
  const said = /Your AI sent no answer/
  const show = (turn: Partial<ChatTurn>) =>
    render(
      <MemoryRouter>
        <Results turn={{ question: 'q', answer: '', tools: [], ...turn }} />
      </MemoryRouter>,
    )
  it.each([{}, { answer: ' \n' }, { tools: [{ call: { id: '1', name: 'list_applications', arguments: {} }, result: '{"total":0,"message":"The tracker is empty."}' }] }])('says so and gives a next step: %j', (turn) => {
    show(turn)
    expect(screen.getByText(said)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'board' })).toHaveAttribute('href', '/board')
    expect(screen.queryByText(/tracker is empty/)).toBeNull()
  })
  it.each([
    { answer: 'Two roles.' },
    { blocked: 'answer' as const },
    { stopped: true },
    { failed: true },
    { tools: [{ call: { id: '1', name: 'update_application', arguments: {} }, result: null }] },
  ])('is not claimed when something else is the matter: %j', (turn) => {
    show(turn)
    expect(screen.queryByText(said)).toBeNull()
  })
})

it.each([
  ['update_application', /change was declined, or we got no word that it was made/],
  ['list_applications', /Looking in your tracker didn't go through/],
  ['search_board', /The search didn't go through/],
  ['check_job', /The check didn't go through/],
])('says which kind of call failed (%s)', (name, said) => {
  const call = { id: '1', name, arguments: {} }
  const turn = { question: 'q', answer: 'a', tools: [{ call, result: toolError('no') }] }
  render(
    <MemoryRouter>
      <Results turn={turn} />
    </MemoryRouter>,
  )
  expect(screen.getByText(said)).toBeInTheDocument()
})
