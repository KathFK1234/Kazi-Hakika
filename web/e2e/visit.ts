import { chromium, type Browser, type BrowserContextOptions, type Page } from 'playwright-core'
import { scriptedAi } from './scriptedAi.ts'

export const SITE = process.env.SITE_URL ?? 'http://localhost:8123'
export const PHONE = { viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true }

let browser: Browser
beforeAll(async () => {
  browser = await chromium.launch({ channel: 'chrome' })
})
afterAll(() => browser.close())

export type Visit = {
  page: Page
  /** What the browser complained about: blocked by the page policy, or thrown. */
  complaints: string[]
  /** Requests to anywhere but this site. */
  outside: string[]
  /** The tool calls our server received. */
  called: { name: string; arguments: Record<string, unknown> }[]
}

type Options = BrowserContextOptions & { ai?: boolean; path?: string; as?: string }

export async function visit(options: Options, test: (v: Visit) => Promise<void>) {
  const { ai = true, path = '/ask', as, ...context } = options
  const tab = await browser.newContext(context)
  // No test reaches a real site: anything not answered in the test fails.
  await tab.route((url) => url.origin !== SITE, (route) => route.abort())
  if (as) await signIn(tab.request, as)
  const page = await tab.newPage()
  page.setDefaultTimeout(10_000)
  const v: Visit = { page, complaints: [], outside: [], called: [] }
  if (ai) await page.addInitScript(scriptedAi)
  page.on('console', (m) => {
    if (/Content Security Policy|violates/i.test(m.text())) v.complaints.push(m.text())
  })
  page.on('pageerror', (e) => v.complaints.push(String(e)))
  tab.on('request', (r) => {
    if (!r.url().startsWith(SITE)) v.outside.push(r.url())
    if (new URL(r.url()).pathname.startsWith('/api/assistant/') && r.method() === 'POST') {
      const body = r.postDataJSON() as { method: string; params: Visit['called'][number] }
      if (body.method === 'tools/call') v.called.push(body.params)
    }
  })
  try {
    await page.goto(`${SITE}${path}`)
    await page.getByRole('heading', { level: 1, name: /^Ask / }).waitFor()
    await test(v)
    expect(v.complaints).toEqual([])
  } finally {
    await tab.close()
  }
}

/** As tests/ask_site.py made them. */
export async function signIn(request: Page['request'], handle: string) {
  const answer = await request.post(`${SITE}/api/auth/login`, {
    data: { email: `${handle}@example.com`, password: 'correct horse battery' }, // pragma: allowlist secret
    headers: { origin: SITE },
  })
  expect(answer.status()).toBe(200)
}

export async function send(page: Page, question: string) {
  await page.getByRole('textbox').fill(question)
  // Enter starts a new line on a phone.
  await page.getByRole('button', { name: 'Send' }).click()
}

export async function ask(page: Page, question: string) {
  await send(page, question)
  await answered(page)
}

/** The answer has ended, and the box takes another question. */
export async function answered(page: Page) {
  await page.locator('.aic-log[aria-busy="false"] .aic-turn').last().waitFor()
  await page.getByRole('button', { name: 'Stop' }).waitFor({ state: 'detached' })
}

export const noWiderThanTheScreen = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)
