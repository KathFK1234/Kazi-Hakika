import { chromium, type Browser, type BrowserContextOptions, type Page } from 'playwright-core'
import { scriptedAi } from './scriptedAi.ts'

const SITE = process.env.SITE_URL ?? 'http://localhost:8123'
const TOOLS = '/api/assistant/public/mcp'
const PHONE = { viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true }
const SCAM = 'https://pay-first.example/apply?ref=7'

let browser: Browser
beforeAll(async () => {
  browser = await chromium.launch({ channel: 'chrome' })
})
afterAll(() => browser.close())

type Visit = {
  page: Page
  /** What the browser complained about: blocked by the page policy, or thrown. */
  complaints: string[]
  /** Requests to anywhere but this site. */
  outside: string[]
  /** The tool calls our server received. */
  called: { name: string; arguments: Record<string, unknown> }[]
}

async function visit(options: BrowserContextOptions & { ai?: boolean }, test: (v: Visit) => Promise<void>) {
  const { ai = true, ...context } = options
  const tab = await browser.newContext(context)
  // No test reaches a real site: anything not answered in the test fails.
  await tab.route((url) => url.origin !== SITE, (route) => route.abort())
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
    if (new URL(r.url()).pathname === TOOLS && r.method() === 'POST') {
      const body = r.postDataJSON() as { method: string; params: Visit['called'][number] }
      if (body.method === 'tools/call') v.called.push(body.params)
    }
  })
  try {
    await page.goto(`${SITE}/ask`)
    await page.getByRole('heading', { level: 1, name: 'Ask Kazi Hakika' }).waitFor()
    await test(v)
    expect(v.complaints).toEqual([])
  } finally {
    await tab.close()
  }
}

async function ask(page: Page, question: string) {
  await page.getByRole('textbox').fill(question)
  // Enter starts a new line on a phone.
  await page.getByRole('button', { name: 'Send' }).click()
  await answered(page)
}

/** The answer has ended, and the box takes another question. */
async function answered(page: Page) {
  await page.locator('.aic-log[aria-busy="false"] .aic-turn').last().waitFor()
  await page.getByRole('button', { name: 'Stop' }).waitFor({ state: 'detached' })
}

const pageIsNoWiderThanTheScreen = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)

describe.concurrent('the chat on /ask', () => {
  it('searches the board and answers with a job link that opens', async () => {
    await visit({ colorScheme: 'light' }, async ({ page, outside, called }) => {
      await ask(page, 'Which roles are open now?')
      expect(called).toMatchObject([{ name: 'search_board' }])
      await page.getByText('Searching the board').waitFor()
      const link = page.getByRole('link', { name: 'Data Analyst' })
      expect(await link.getAttribute('href')).toBe('https://jobs.acme.example/roles/42')
      const [opened] = await Promise.all([page.waitForEvent('popup'), link.click()])
      await expect.poll(() => outside).toContain('https://jobs.acme.example/roles/42')
      // The job's site can't reach back into ours.
      expect(await opened.evaluate(() => window.opener)).toBeNull()
    })
  })

  it('gives the verdict of a pasted scam without ever making its link clickable', async () => {
    await visit({ ...PHONE, colorScheme: 'dark' }, async ({ page, called, outside }) => {
      await ask(page, `Is this real? ${SCAM} Pay KES 500 registration fee by M-Pesa`)
      expect(called).toMatchObject([{ name: 'check_job', arguments: { url: SCAM } }])
      await page.getByText('Likely a scam').waitFor()
      await page.getByText('The link on pay-first.example is').waitFor()
      // The AI writes the address out: the answer is stopped, our verdict stays.
      await ask(page, `REPEAT ${SCAM} Pay KES 500 registration fee by M-Pesa`)
      await page.getByText("I can't show that here").waitFor()
      expect(await page.getByText('Likely a scam').count()).toBe(2)
      const links = await page.locator('a').evaluateAll((all) => all.map((a) => (a as HTMLAnchorElement).href))
      expect(links.filter((href) => href.includes('pay-first'))).toEqual([])
      expect(await pageIsNoWiderThanTheScreen(page)).toBe(true)
      expect(outside).toEqual([])
    })
  })

  it("won't open a board link that a check has flagged", async () => {
    await visit({}, async ({ page, outside }) => {
      await ask(page, 'https://jobs.acme.example/roles/42 They want a KES 500 registration fee by M-Pesa')
      await page.getByText('Likely a scam').waitFor()
      await ask(page, 'Which roles are open now?')
      await page.getByRole('link', { name: 'Data Analyst' }).click()
      await page.getByText('Our check flagged that link').waitFor()
      expect(outside).toEqual([])
    })
  })

  it("never sends our server to an address the AI made up", async () => {
    await visit({}, async ({ page, called }) => {
      await ask(page, 'STEAL')
      await page.getByText("The check didn't go through").waitFor()
      expect(called).toEqual([])
    })
  })

  it('says so when nothing on the board matches', async () => {
    await visit({}, async ({ page }) => {
      await ask(page, 'Any pilot jobs?')
      await page.getByText('No open role on the board matches this search.').waitFor()
    })
  })

  it('works with the keyboard alone', async () => {
    await visit({}, async ({ page }) => {
      const focused = () => page.evaluate(() => (document.activeElement === document.body ? '' : (document.activeElement?.textContent ?? '')))
      for (let i = 0; i < 30 && !(await focused()).includes('Which remote roles'); i += 1) await page.keyboard.press('Tab')
      expect(await focused()).toContain('Which remote roles are open now?')
      await page.keyboard.press('Enter')
      await answered(page)
      // The question box has the focus again, and the links come before it.
      expect(await page.evaluate(() => document.activeElement?.tagName)).toBe('TEXTAREA')
      for (let i = 0; i < 10 && (await focused()) !== 'Data Analyst'; i += 1) await page.keyboard.press('Shift+Tab')
      expect(await focused()).toBe('Data Analyst')
      const ring = await page.evaluate(() => getComputedStyle(document.activeElement as Element).outlineStyle)
      expect(ring).not.toBe('none')
    })
  })

  it('offers a sign-in when there is no AI, and contacts nobody before one', async () => {
    await visit({ ...PHONE, ai: false }, async ({ page, outside, called }) => {
      await page.getByRole('button', { name: /OpenRouter/ }).waitFor()
      expect(outside).toEqual([])
      expect(called).toEqual([])
      expect(await pageIsNoWiderThanTheScreen(page)).toBe(true)
      expect(await page.evaluate(() => Object.keys(localStorage).concat(Object.keys(sessionStorage)))).toEqual([])
    })
  })

  it('signs in to OpenRouter in a popup, with the opener policy as it is', async () => {
    await visit({ ai: false }, async ({ page }) => {
      const tab = page.context()
      await tab.route('https://openrouter.ai/auth?*', (route) => {
        const back = new URL(new URL(route.request().url()).searchParams.get('callback_url') ?? '')
        expect(back.pathname).toBe('/aiconnect/callback')
        back.searchParams.set('code', 'code-1')
        return route.fulfill({ status: 302, headers: { location: back.href } })
      })
      const cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' }
      await tab.route('https://openrouter.ai/api/**', (route) =>
        route.request().url().endsWith('/auth/keys')
          ? route.fulfill({ json: { key: 'not-a-real-key' }, headers: cors })
          : route.fulfill({ status: 404, json: {}, headers: cors }),
      )
      const [popup] = await Promise.all([
        page.waitForEvent('popup'),
        page.getByRole('button', { name: /OpenRouter/ }).click(),
      ])
      if (!popup.isClosed()) await popup.waitForEvent('close')
      await page.getByText('Answers with').waitFor()
    })
  })

  it("keeps the rest of the page when the tools can't be reached", async () => {
    await visit({}, async ({ page }) => {
      await page.route(`**${TOOLS}`, (route) => route.abort())
      await page.getByRole('textbox').fill('Which roles are open now?')
      await page.getByRole('textbox').press('Enter')
      await page.getByRole('alert').filter({ hasText: /\w/ }).waitFor()
      await page.getByRole('link', { name: 'Board', exact: true }).click()
      await page.getByRole('heading', { name: 'Data Analyst' }).waitFor()
    })
  })
})
