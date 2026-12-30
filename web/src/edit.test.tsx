import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppRoutes } from './App'
import { MemoryRouter } from 'react-router'
import { AuthProvider } from './auth'
import { todayInKenya } from './dates'
import { app, ME, META, mockApi } from './test/mockApi'

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  )
}

it('saves only what was changed, so a change made elsewhere meanwhile stays', async () => {
  const calls = mockApi({
    'GET /api/meta': META,
    'GET /api/auth/me': ME,
    'GET /api/applications': { items: [], total: 0, next_offset: null },
    'GET /api/applications/a1': { ...app({ tags: ['backend'], notes: 'Old' }), events: [] },
    'PATCH /api/applications/a1': { ...app({ stage: 'applied' }), events: [] },
  })
  renderAt('/applications/a1')
  await userEvent.selectOptions(await screen.findByLabelText('Stage'), 'applied')
  await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
  // Not applied_on either: sending it would stop the server filling it in.
  expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ stage: 'applied' })
})

const HELD = { ...app({ stage: 'applied', applied_on: '2026-01-05', deadline: '2030-01-01' }), events: [] }
const page = { 'GET /api/meta': META, 'GET /api/auth/me': ME, 'GET /api/applications/a1': HELD }

it('offers no day after today in Kenya as the date applied, and says why one is refused', async () => {
  const message = "The date you applied can't be in the future: today is 2026-12-30 in Kenya."
  mockApi({
    ...page,
    'PATCH /api/applications/a1': () => ({
      status: 422,
      body: { detail: [{ type: 'value_error', loc: ['body', 'applied_on'], msg: `Value error, ${message}` }] },
    }),
  })
  renderAt('/applications/a1')
  const applied = await screen.findByLabelText('Applied on')
  expect(applied).toHaveAttribute('max', todayInKenya())
  expect(screen.getByLabelText('Deadline')).not.toHaveAttribute('max')
  await userEvent.type(screen.getByLabelText('Notes'), 'x')
  await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  expect(await screen.findByText(message)).toBeInTheDocument()
  expect(applied).toHaveFocus()
  expect(applied).toHaveAccessibleDescription(message)
})

it.each([
  ['Deadline', '/applications/a1', 'Save changes'],
  ['Applied on', '/applications/a1', 'Save changes'],
  ['Applied on', '/applications/new', 'Add role'],
])('does not send a date that is only half typed (%s, %s)', async (label, path, button) => {
  const calls = mockApi(page)
  renderAt(path)
  const date = await screen.findByLabelText(label)
  // jsdom has no half-typed dates. A browser gives the page '' for one, so
  // without this a date that was saved before would be cleared.
  Object.defineProperty(date, 'validity', { value: { badInput: true } })
  await userEvent.click(screen.getByRole('button', { name: button }))
  expect(await screen.findByText('Finish the date or clear it.')).toBeInTheDocument()
  expect(date).toHaveFocus()
  // Pressed again: the same message, and back to the field once more.
  await userEvent.click(screen.getByRole('button', { name: button }))
  expect(date).toHaveFocus()
  expect(calls.some((c) => c.method !== 'GET')).toBe(false)
})
