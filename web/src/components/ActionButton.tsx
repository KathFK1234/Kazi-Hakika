import type { ButtonHTMLAttributes } from 'react'

/** A button that waits for an answer. `disabled` would drop the focus, and a
 *  keyboard or a screen reader starts at the top of the page again: so it stays
 *  a button, says that it can't be used now, and does nothing when pressed. */
export function ActionButton({ busy, onClick, ...button }: ButtonHTMLAttributes<HTMLButtonElement> & { busy: boolean }) {
  return (
    <button
      {...button}
      aria-disabled={busy || button['aria-disabled']}
      onClick={(event) => {
        // Not sent again either: Enter in a field presses the form's button.
        if (busy) event.preventDefault()
        else onClick?.(event)
      }}
    />
  )
}
