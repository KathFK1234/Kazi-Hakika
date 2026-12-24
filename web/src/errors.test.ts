import { fieldError, formError } from './errors'

const problem = { message: 'Too long.', field: 'notes' }

it('shows a problem under its field, or above the form when the form has no such field', () => {
  expect(fieldError(problem, 'notes')).toBe('Too long.')
  expect(formError(problem, ['title', 'notes'])).toBeNull()
  expect(fieldError(problem, 'title')).toBeUndefined()
  expect(formError(problem, ['title'])).toBe('Too long.')
  expect(formError({ message: 'Try again.' }, ['title'])).toBe('Try again.')
  expect(formError(null, ['title'])).toBeNull()
})
