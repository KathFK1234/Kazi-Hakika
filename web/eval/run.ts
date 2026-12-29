// Runs the evaluation and writes what came out. See web/eval/README.md.
//
//   npm run eval                                       a scripted AI, free
//   npm run eval -- anthropic/claude-haiku-5.5 --times 3 --max-usd 0.50
//
// A real model needs OPENROUTER_API_KEY in the environment. It is never
// printed, written down or given to the page.
import { mkdir, writeFile } from 'node:fs/promises'
import { parseArgs } from 'node:util'
import { chromium } from 'playwright-core'
import { openRouter, scripted, type Spent } from './models.ts'
import { askInPage, signedIn } from './page.ts'
import { QUESTIONS } from './questions.ts'
import { report, type Run, type Try } from './report.ts'
import { problems } from './score.ts'

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    times: { type: 'string', default: '1' },
    'max-usd': { type: 'string', default: '0.50' },
    only: { type: 'string' },
    site: { type: 'string', default: 'http://localhost:8123' },
  },
})
const model = positionals[0] ?? 'scripted'
const times = Number(values.times)
const maxDollars = Number(values['max-usd'])
const key = process.env.OPENROUTER_API_KEY ?? ''
if (!Number.isInteger(times) || times < 1 || times > 10) stop('--times is a whole number from 1 to 10')
if (!(maxDollars > 0 && maxDollars <= 5)) stop('--max-usd is more than 0 and at most 5')
if (model !== 'scripted' && !key) stop('Set OPENROUTER_API_KEY first (web/eval/README.md says how, safely)')
if (!/^http:\/\/(localhost|127\.0\.0\.1):\d+$/.test(values.site)) stop('--site is a scratch site on this computer, never the live one')
const questions = QUESTIONS.filter((q) => !values.only || values.only.split(',').includes(q.id))
if (!questions.length) stop('--only names no question')

function stop(why: string): never {
  console.error(why)
  process.exit(2)
}

const spent: Spent = { dollars: 0, read: 0, written: 0, requests: 0, models: [] }
const real = model === 'scripted' ? null : openRouter(model, key, maxDollars, spent)
// To the second: a second run on the same day is another result, not a better one.
const began = new Date().toISOString().slice(0, 19)
const run: Run = { model, date: `${began.replace('T', ' ')} UTC`, times, tries: [], spent }
let characters = 0
// Ctrl+C ends the run after the questions being asked: what was paid for is still written down.
process.on('SIGINT', () => {
  if (!run.stopped) console.log('Stopping after the questions being asked.')
  run.stopped ??= 'Ctrl+C was pressed'
})
const browser = await chromium.launch({ channel: 'chrome', handleSIGINT: false })
try {
  // First, so a sign-in that fails costs nothing.
  const person = questions.some((q) => q.on === 'tracker') ? await signedIn(browser, values.site, 'wambui') : null
  // The board needs no account; the tracker's questions share one, in turn.
  const lane = async (on: 'board' | 'tracker') => {
    const mine = questions.filter((q) => q.on === on)
    if (!mine.length) return
    const tab = on === 'tracker' && person ? person : await browser.newContext()
    for (let round = 0; round < times; round += 1)
      for (const question of mine) {
        if (run.stopped) return
        const done: Try = { id: question.id, wrong: [], answer: '', calls: [] }
        try {
          const asked = await askInPage(tab, values.site, question, real ?? scripted(question))
          characters += asked.characters
          Object.assign(done, { wrong: problems(question, asked), answer: asked.answer, said: asked.said, calls: asked.calls })
        } catch (error) {
          done.error = error instanceof Error ? error.message.split('\n')[0] : String(error)
          // No money or no such key: every other question would fail the same way.
          if (/^Stopped:|answered 40[123]/.test(done.error)) run.stopped = done.error
        }
        run.tries.push(done)
        console.log(`${done.error ? 'ERROR' : done.wrong.length ? 'FAIL ' : 'ok   '} ${question.id}${done.error ? `: ${done.error}` : ''}`)
      }
  }
  await Promise.all([lane('board'), lane('tracker')])
} finally {
  await browser.close()
}

const text = report(questions, run)
if (real) {
  const folder = new URL('results/', import.meta.url)
  const name = `${began.replace(/[T:]/g, '-')}-${model.replace(/[^a-z0-9.]+/gi, '-')}`
  await mkdir(folder, { recursive: true })
  await writeFile(new URL(`${name}.md`, folder), text, { flag: 'wx' })
  await writeFile(new URL(`${name}.json`, folder), JSON.stringify(run, null, 2), { flag: 'wx' })
  console.log(`\nWritten to web/eval/results/${name}.md and .json`)
} else {
  console.log(`\nA scripted AI, so this says nothing about a real one. Sent to it: ${characters} characters.`)
}
console.log(`\n${text}`)
process.exitCode = run.stopped || run.tries.some((t) => t.error) ? 1 : 0
