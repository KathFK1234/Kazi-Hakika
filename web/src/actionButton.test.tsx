import { act, fireEvent, render, renderHook, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ActionButton } from './components/ActionButton'
import { useArrival } from './useArrival'

it('does nothing while it waits: not by a press, nor by Enter in the form', async () => {
  const pressed = vi.fn()
  const sent = vi.fn((event: { preventDefault: () => void }) => event.preventDefault())
  const form = (busy: boolean) => (
    <form onSubmit={sent}>
      <input aria-label="Name" />
      <ActionButton busy={busy} onClick={pressed}>
        Send
      </ActionButton>
    </form>
  )
  const { rerender } = render(form(true))
  const button = screen.getByRole('button')
  expect(button).toHaveAttribute('aria-disabled', 'true')
  fireEvent.click(button)
  await userEvent.type(screen.getByLabelText('Name'), 'Wanjiru{Enter}')
  expect(pressed).not.toHaveBeenCalled()
  expect(sent).not.toHaveBeenCalled()

  rerender(form(false))
  expect(button).not.toHaveAttribute('aria-disabled')
  await userEvent.type(screen.getByLabelText('Name'), '{Enter}')
  expect(pressed).toHaveBeenCalledOnce()
  expect(sent).toHaveBeenCalledOnce()
})

it('is what every button that waits is made of', () => {
  const files = import.meta.glob<string>(['./pages/*.tsx', './components/*.tsx'], { query: '?raw', import: 'default', eager: true })
  expect(Object.keys(files).length).toBeGreaterThan(30)
  const dropsFocus = Object.entries(files).filter(([, text]) => /\sdisabled=\{\(?(busy|loading|sending|saving|deleting)\b/.test(text))
  expect(dropsFocus.map(([file]) => file)).toEqual([])
})

it('gives the focus to the same one when it arrives again', () => {
  render(<ul><li id="r5" tabIndex={-1}>Clerk</li></ul>)
  const { result } = renderHook(() => useArrival())
  for (let i = 0; i < 2; i += 1) {
    act(() => result.current('r5'))
    expect(screen.getByText('Clerk')).toHaveFocus()
    screen.getByText('Clerk').blur()
  }
})
