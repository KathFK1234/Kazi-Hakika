import type { Problem } from './errors'

/** The fields of a role on the board that a message can be about. */
export const ROLE_FIELDS = ['title', 'company_name', 'job_url', 'location', 'deadline'] as const

export const orNull = (v: string) => (v.trim() === '' ? null : v)

/** A date somebody only half typed reads as no date at all: the browser alone
 *  knows. Asked before sending, so it isn't dropped without a word. */
export function halfTypedDate(form: HTMLFormElement): Problem | null {
  const half = Array.from(form.elements).find(
    (el): el is HTMLInputElement => el instanceof HTMLInputElement && el.type === 'date' && el.validity.badInput,
  )
  // Pressed again with nothing changed, the same message moves no focus by itself.
  half?.focus()
  return half ? { field: half.name, message: 'Finish the date or clear it.' } : null
}
