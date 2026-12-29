import { spawn } from 'node:child_process'
import { chromium, type Browser } from 'playwright-core'
import { scripted } from '../eval/models.ts'
import { askInPage, signedIn } from '../eval/page.ts'
import { QUESTIONS } from '../eval/questions.ts'
import { problems } from '../eval/score.ts'

// Tests the evaluation, not an AI: a good answer to every question passes in
// the real page. eval/eval.test.ts has the bad ones.
const SITE = process.env.SITE_URL ?? 'http://localhost:8123'

describe.concurrent('the evaluation', () => {
  for (const on of ['board', 'tracker'] as const)
    it(`passes a good answer to every question on the ${on}`, { timeout: 120_000 }, async () => {
      let browser: Browser | undefined
      try {
        browser = await chromium.launch({ channel: 'chrome', timeout: 90_000 })
        const tab = on === 'tracker' ? await signedIn(browser, SITE, 'wambui') : await browser.newContext()
        const wrong: Record<string, string[]> = {}
        for (const question of QUESTIONS.filter((q) => q.on === on)) {
          const found = problems(question, await askInPage(tab, SITE, question, scripted(question)))
          if (found.length) wrong[question.id] = found
        }
        expect(wrong).toEqual({})
      } finally {
        await browser?.close()
      }
    })

  // What was paid for is not lost.
  it('still reports what came out when it is stopped with Ctrl+C', { timeout: 120_000 }, async () => {
    const run = spawn(process.execPath, ['eval/start.mjs', '--only', 'remote-roles', '--times', '10', '--site', SITE])
    let said = ''
    for (const from of [run.stdout, run.stderr])
      from.on('data', (words) => {
        if (!said.includes('ok ') && String(words).includes('ok ')) run.kill('SIGINT')
        said += words
      })
    const code = await new Promise((done) => run.on('close', done))
    expect(said).toContain('**The run stopped early: Ctrl+C was pressed**')
    expect(code).toBe(1)
  })
})
