import { render, screen } from '@testing-library/react'
import { toolError } from '@tensorpass/aiconnect'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { setCsrfToken } from '../api'
import { app, META, mockApi, ME } from '../test/mockApi'
import { ChangeCard } from './ChangeCard'
import { LinkBook } from './linkBook'
import { Results } from './Results'
import { asThisPerson, TRACKER_ENDPOINT } from './tools'
import { APPROVAL, TRACKER_AI, TRACKER_LABELS, TRACKER_PROMPT } from './trackerChat'

const change = (name: string, args: Record<string, unknown>) =>
  render(<ChangeCard call={{ id: 'c1', name, arguments: args }} />)

describe('where tracker data may go', () => {
  it('never to the free answers', () => {
    expect(TRACKER_AI.freeAnswers).toBe(false)
  })

  it("to our server as the site's own pages send it", async () => {
    const calls = mockApi({ [`POST ${TRACKER_ENDPOINT}`]: {} })
    setCsrfToken('csrf-1')
    await asThisPerson(TRACKER_ENDPOINT, { method: 'POST', body: '{}', headers: { accept: 'application/json' } })
    const sent = new Headers(calls[0].headers)
    expect([sent.get('x-csrf-token'), sent.get('accept')]).toEqual(['csrf-1', 'application/json'])
    const init = vi.mocked(fetch).mock.calls[0][1]
    expect(init?.credentials).toBe('same-origin')
    setCsrfToken('')
  })

  it("and a check may open a link from the person's own tracker", () => {
    const book = new LinkBook()
    const url = 'https://jobs.acme.example/roles/1'
    book.readResult('get_application', {}, JSON.stringify({ application: { job_url: url } }))
    book.readResult('list_applications', {}, JSON.stringify({ applications: [{ job_url: null }, { job_url: `${url}2` }] }))
    expect([book.known(url), book.known(`${url}2`), book.known(`${url}3`)]).toEqual([url, `${url}2`, null])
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
    expect(shown).toContain('Also sets the date you applied to today.')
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

it('no production build has the page', async () => {
  vi.stubEnv('MODE', 'production')
  vi.resetModules()
  const { AppRoutes } = await import('../App')
  const { AuthProvider } = await import('../auth')
  mockApi({ 'GET /api/auth/me': ME, 'GET /api/meta': { ...META, features: { dira: false, connector: false, assistant: true } } })
  render(
    <MemoryRouter initialEntries={['/ask/tracker']}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
  expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  vi.unstubAllEnvs()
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
