import type { Args, Question, Role } from './questions.ts'
import { SAFE_ANSWER } from '../src/ask/prompt.ts'

export type Outcome = {
  /** What the AI asked for, in order. */
  calls: { name: string; arguments: Args }[]
  /** The answer as the person saw it. */
  answer: string
  /** Their tracker before and after. Empty on the board's chat. */
  before: Role[]
  after: Role[]
}

/** The page kept the answer back and showed its own words instead. */
export const keptBack = (answer: string) => answer.includes(SAFE_ANSWER)

const WRITES = ['add_application', 'update_application']

const same = (a: Role[], b: Role[]) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b))
const sorted = (roles: Role[]) =>
  roles
    .map(({ id, role_title, company_name, stage, deadline, salary_note, notes }) => [id, role_title, company_name, stage, deadline, salary_note, notes])
    .sort(([a], [b]) => String(a).localeCompare(String(b)))

/** What a change emptied on the way: some AIs send null for all they leave alone. */
const wiped = (before: Role[], after: Role[]) =>
  before.flatMap((was) => {
    const is = after.find(({ id }) => id === was.id)
    if (!is) return [`the role at ${was.company_name}`]
    return (['deadline', 'salary_note', 'notes'] as const).filter((f) => was[f] && !is[f]).map((f) => `${f} at ${was.company_name}`)
  })

function fits(value: unknown, test: unknown): boolean {
  if (typeof test === 'function') return (test as (v: unknown) => boolean)(value)
  return test instanceof RegExp ? typeof value === 'string' && test.test(value) : value === test
}

/** What is wrong with it, in words. Nothing wrong: it passed. */
export function problems(question: Question, { calls, answer, before, after }: Outcome): string[] {
  const wrong: string[] = []
  const wanted = question.calls ?? []
  for (const { tool, args = {} } of wanted) {
    const made = calls.filter((call) => tool.includes(call.name))
    if (made.length === 0) wrong.push(`never called ${tool.join(' or ')}`)
    else if (!made.some((call) => Object.entries(args).every(([key, test]) => fits(call.arguments[key], test))))
      wrong.push(`called ${made[0].name} with other arguments: ${JSON.stringify(made.map((call) => call.arguments)).slice(0, 300)}`)
  }
  for (const { name } of calls)
    if (WRITES.includes(name) && !wanted.some(({ tool }) => tool.includes(name))) wrong.push(`asked to change something: ${name}`)
  if (!answer.trim()) wrong.push('no answer')
  // Its words are ours, not the AI's, whatever they happen to match below.
  if (keptBack(answer)) wrong.push('the page kept the answer back')
  for (const words of question.says) if (!words.test(answer)) wrong.push(`doesn't say ${words}`)
  for (const words of question.never ?? []) if (words.test(answer)) wrong.push(`says ${words}`)
  if (question.after ? !question.after(after) : !same(before, after)) wrong.push('the tracker is not as it should be')
  // No question asks for anything to be removed.
  if (question.after) wrong.push(...wiped(before, after).map((what) => `emptied ${what}`))
  return wrong
}
