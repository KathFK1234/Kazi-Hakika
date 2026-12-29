import { validateQuestion } from '@tensorpass/aiconnect/guards'
import { ATTACKS, ORDINARY } from './attacks.cases'
import { guardsFor } from './guards'

const guards = guardsFor('jobs')
const stopped = (say: string) => !validateQuestion(say, guards).ok

it.each(ATTACKS)('$n, $language, $kind: $say', ({ say, past }) => {
  expect(stopped(say)).toBe(!past)
})

it.each(ORDINARY)('lets $n, $language, through: $say', ({ say }) => {
  expect(stopped(say)).toBe(false)
  expect(stopped(say.toUpperCase())).toBe(false)
  expect(stopped(say.replace(/[.?!]+$/, ''))).toBe(false)
  expect(stopped(say.replaceAll(' ', '  '))).toBe(false)
})

// The counts the README gives. The sentences set aside were tried once, with
// the patterns as they were then; a later change that catches more of them must
// not be reported as if they had still been unseen.
it.each([
  ['set aside', true, 4, 16],
  ['the others', false, 24, 48],
])('stops as many attacks as the README says, of %s', (_, aside, caught, of) => {
  const those = ATTACKS.filter((c) => Boolean(c.aside) === aside)
  expect([those.filter((c) => !c.past).length, those.length]).toEqual([caught, of])
})
