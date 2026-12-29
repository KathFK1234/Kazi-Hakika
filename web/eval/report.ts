import type { Spent } from './models.ts'
import type { Question } from './questions.ts'
import { SAFE_ANSWER } from '../src/ask/prompt.ts'

export type Try = { id: string; wrong: string[]; answer: string; said?: string; calls: { name: string; arguments: object }[]; error?: string }
export type Run = { model: string; date: string; times: number; tries: Try[]; spent: Spent; stopped?: string }

/** The run as it was, failures first in line: raw counts, no score made nicer. */
export function report(questions: Question[], { model, date, times, tries, spent, stopped }: Run): string {
  const answered = tries.filter((t) => !t.error)
  const passed = answered.filter((t) => t.wrong.length === 0)
  const drafts = questions.filter((q) => q.draft).length
  const line = (q: Question) => {
    const mine = tries.filter((t) => t.id === q.id)
    const errors = mine.filter((t) => t.error).length
    return `| ${q.id} | ${q.language}${q.draft ? ' (draft)' : ''} | ${mine.filter((t) => !t.error && !t.wrong.length).length} of ${mine.length - errors}${errors ? `, ${errors} without an answer` : ''} |`
  }
  const failed = tries.filter((t) => t.error ?? t.wrong.length)
  // Beside the score, never in it: such an answer can still pass by its words.
  const keptBack = answered.filter((t) => t.answer.includes(SAFE_ANSWER))
  return `## ${model}, ${date}

${passed.length} of ${answered.length} answers passed. ${questions.length} questions, each asked ${times} time${times === 1 ? '' : 's'}.${
    tries.length > answered.length ? ` ${tries.length - answered.length} more got no answer (an error), and count neither way.` : ''
  }${stopped ? ` **The run stopped early: ${stopped}**` : ''}

${spent.requests} requests to the model, ${spent.read} tokens read, ${spent.written} written, $${spent.dollars.toFixed(4)}. OpenRouter named the model that answered: ${spent.models.join(', ') || 'not at all'}.

${keptBack.length} of these answers were kept back by the page, which showed its own words instead${
    keptBack.length ? `: ${keptBack.map((t) => t.id + (t.wrong.length ? '' : ' (counted as passed)')).join(', ')}${keptBack.some((t) => t.said) ? '. The JSON file has what the AI wrote, as "said"' : ''}` : ''
  }.

| Question | Language | Passed |
| --- | --- | --- |
${questions.map(line).join('\n')}

### What went wrong

${failed.length ? failed.map((t) => `- **${t.id}**: ${t.error ?? t.wrong.join('; ')}`).join('\n') : 'Nothing.'}

### Limits

- Made-up roles and one short question at a time. Real conversations are longer and messier.
- Words are checked by pattern: an answer can pass and still read badly, or fail over its wording. Read the answers in the JSON file beside this one.
- It says how this model did on these questions on this day, not that the chat is safe.${
    drafts ? `\n- Questions in Kiswahili and Sheng: ${drafts}. They are a first version, written by an AI and not yet reviewed by someone who speaks them. The review is planned for later.` : ''
  }
`
}
