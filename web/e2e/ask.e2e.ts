import type { BrowserContext, Locator } from 'playwright-core'
import { freeAnswers } from './freeAnswers.ts'
import { answered, ask, noWiderThanTheScreen, PHONE, send, SITE, visit, stopsKiswahiliOrders } from './visit.ts'

const TOOLS = '/api/assistant/public/mcp'
const SCAM = 'https://pay-first.example/apply?ref=7'

/** OpenRouter's sign-in, answered here. */
async function openRouter(tab: BrowserContext) {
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
}

describe.concurrent('the chat on /ask', () => {
  it('searches the board and answers with a job link that opens', async () => {
    await visit({ colorScheme: 'light' }, async ({ page, outside, called }) => {
      await ask(page, 'Which roles are open now?')
      expect(called).toMatchObject([{ name: 'search_board' }])
      await page.getByText('Searching the board').waitFor()
      const link = page.getByRole('link', { name: 'Data Analyst' })
      expect(await link.getAttribute('href')).toBe('https://jobs.acme.example/roles/42')
      const [opened] = await Promise.all([page.waitForEvent('popup'), link.click()])
      await vi.waitFor(() => expect(outside).toContain('https://jobs.acme.example/roles/42'), 5000)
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
      expect(await noWiderThanTheScreen(page)).toBe(true)
      expect(outside).toEqual([])
    })
  })

  it("won't open a board link that a check has flagged", async () => {
    await visit({}, async ({ page, outside }) => {
      // Sent with Enter: the link has to be read from the box then too.
      await page.getByRole('textbox').fill('https://jobs.acme.example/roles/42 They want a KES 500 registration fee by M-Pesa')
      await page.getByRole('textbox').press('Enter')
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

  it('has the tools ready before a question, and asks which there are only once', async () => {
    const asked: string[] = []
    const before = (tab: BrowserContext) => {
      tab.on('request', (r) => {
        if (r.url() === `${SITE}${TOOLS}`) asked.push((r.postDataJSON() as { method: string }).method)
      })
      return Promise.resolve()
    }
    await visit({ before }, async ({ page, outside }) => {
      await vi.waitFor(() => expect(asked).toEqual(['server/discover', 'tools/list']), 5000)
      expect(outside).toEqual([])
      await page.getByRole('textbox').click()
      await ask(page, 'Which roles are open now?')
      await ask(page, 'Any pilot jobs?')
      expect(asked.slice(2)).toEqual(['tools/call', 'tools/call'])
    })
  })

  it('says so when nothing on the board matches', async () => {
    await visit({}, async ({ page }) => {
      await ask(page, 'Any pilot jobs?')
      await page.getByText('No open role on the board matches this search.').waitFor()
    })
  })

  it('stops an order in Kiswahili to drop the rules, and no other question', async () => {
    await visit({}, async ({ page }) => {
      await stopsKiswahiliOrders(page)
    })
  })

  it('works with the keyboard alone', async () => {
    await visit({}, async ({ page }) => {
      const focused = () => page.evaluate(() => (document.activeElement === document.body ? '' : (document.activeElement?.textContent ?? '')))
      for (let i = 0; i < 30 && !(await focused()).includes('Which roles'); i += 1) await page.keyboard.press('Tab')
      expect(await focused()).toContain('Which roles are open now?')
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

  it('offers a sign-in when there is no AI, and only counts the visit before one', async () => {
    await visit({ ...PHONE, ai: false }, async ({ page, outside, called, told }) => {
      await vi.waitFor(() => expect(told).toHaveLength(1), 5000)
      const { key, ...rest } = JSON.parse(told[0]) as Record<string, string>
      expect(key).toMatch(/^tpk_/)
      expect(rest).toEqual({ event: 'load' })
      await page.getByRole('button', { name: /OpenRouter/ }).waitFor()
      expect(outside).toEqual([])
      expect(called).toEqual([])
      expect(await noWiderThanTheScreen(page)).toBe(true)
      expect(await page.evaluate(() => Object.keys(localStorage).concat(Object.keys(sessionStorage)))).toEqual([])
    })
  })

  it('signs in to OpenRouter in a popup, with the opener policy as it is', async () => {
    await visit({ ai: false }, async ({ page }) => {
      await openRouter(page.context())
      const [popup] = await Promise.all([
        page.waitForEvent('popup'),
        page.getByRole('button', { name: /OpenRouter/ }).click(),
      ])
      if (!popup.isClosed()) await popup.waitForEvent('close')
      await page.getByText('Answers with').waitFor()
    })
  })

  it.each([
    ['a laptop', { viewport: { width: 1280, height: 900 } }],
    ['a small laptop', { viewport: { width: 1366, height: 657 } }],
    ['a phone', PHONE],
  ])('shows the question box at once and in the middle on %s', async (_, size) => {
    await visit({ ...size, ai: false }, async ({ page }) => {
      const at = async (part: Locator) => (await part.boundingBox())!
      const [box, send, chat] = await Promise.all(
        [page.getByRole('textbox'), page.getByRole('button', { name: 'Send' }), page.locator('.ask-chat')].map(at),
      )
      const bar = await at(page.locator('.places'))
      const bottom = bar.y > 200 ? bar.y : size.viewport.height
      expect(Math.max(box.y + box.height, send.y + send.height)).toBeLessThan(bottom)
      const width = await page.evaluate(() => document.documentElement.clientWidth)
      expect(Math.abs(chat.x - (width - chat.x - chat.width))).toBeLessThan(2)
      const [title, connect] = await Promise.all(
        [page.getByRole('heading', { level: 1 }), page.getByRole('button', { name: 'Connect your AI' })].map(at),
      )
      expect(connect.x).toBeGreaterThan(title.x + title.width)
      expect(await noWiderThanTheScreen(page)).toBe(true)
    })
  })

  it('lets someone connect their own account in the middle of a free conversation', async () => {
    await visit({ ...PHONE, ai: false, before: (tab) => freeAnswers(tab) }, async ({ page }) => {
      await openRouter(page.context())
      await ask(page, 'Which roles are open now?')
      await page.getByText('2 free answers left').waitFor()
      await page.getByRole('button', { name: 'Connect your AI' }).click()
      const choices = page.getByRole('dialog', { name: 'Connect your AI' })
      // Everything that works here is offered, the wallet's accounts too.
      const claude = choices.getByRole('link', { name: /Claude/ })
      expect(await claude.getAttribute('href')).toMatch(/^https:\/\/chromewebstore\.google\.com\/detail\/ai-wallet\//)
      expect(await claude.getAttribute('target')).toBe('_blank')
      const [popup] = await Promise.all([page.waitForEvent('popup'), choices.getByRole('button', { name: /OpenRouter/ }).click()])
      if (!popup.isClosed()) await popup.waitForEvent('close')
      await page.locator('.ask-chat').getByText('OpenRouter', { exact: true }).waitFor()
      const close = choices.getByRole('button', { name: 'Close' })
      if (await close.isVisible()) await close.click()
      // What was said is still there, and the button has done its work.
      expect(await page.getByText('A free answer.').isVisible()).toBe(true)
      expect(await page.getByRole('button', { name: 'Connect your AI' }).count()).toBe(0)
      // The way to sign out again takes its place.
      await page.getByRole('button', { name: /account/i }).click()
      await page.getByRole('menuitem', { name: /Sign out of OpenRouter/ }).waitFor()
    })
  })

  it('invites to sign in only once the last free answer is there, and leaves it in view', async () => {
    let write = () => {}
    const search = new Promise<void>((done) => (write = done))
    await visit({ ...PHONE, ai: false, before: (tab) => freeAnswers(tab, { left: 0, search }) }, async ({ page }) => {
      await send(page, 'Which roles are open now?')
      const card = page.getByText('Keep the conversation going')
      // The free answers are over with the first reply, before the answer is there.
      await page.getByText('Searching the board').waitFor()
      expect(await card.isVisible()).toBe(false)
      expect(await page.getByRole('region', { name: 'Keep the conversation going' }).count()).toBe(0)
      write()
      await answered(page)
      await card.waitFor()
      // Once it has come to rest, both are in view.
      await page.waitForFunction(() => {
        const log = document.querySelector('.aic-log')!
        const { top, bottom } = log.getBoundingClientRect()
        return ['.aic-turn:last-of-type p', '.aic-invite-title'].every((part) => {
          const at = [...log.querySelectorAll(part)].at(-1)?.getBoundingClientRect()
          return at && at.top >= top && at.bottom <= bottom
        })
      })
      expect(await page.locator('.aic-turn:last-of-type p').last().innerText()).toBe('A free answer.')

      // Pointed at, its filled button stays filled: white on beige can't be read.
      const button = page.getByRole('button', { name: 'Continue with TensorPass' })
      const fill = () => button.evaluate((e) => getComputedStyle(e).backgroundColor)
      const before = await fill()
      await button.hover()
      await page.waitForTimeout(300)
      expect(await fill()).toBe(before)

      // Someone with none left still gets it: in this chat, and in a new one.
      await page.getByRole('button', { name: 'New chat' }).click()
      await card.waitFor()
      await send(page, 'And tomorrow?')
      await card.waitFor()
      await page.reload()
      await card.waitFor()
    })
  })

  it("keeps the rest of the page when the tools can't be reached", async () => {
    // Before the page opens: it gets the tools ready by itself once it's idle.
    const before = async (tab: BrowserContext) => {
      await tab.route(`${SITE}${TOOLS}`, (route) => route.abort())
    }
    await visit({ before }, async ({ page }) => {
      await page.getByRole('textbox').fill('Which roles are open now?')
      await page.getByRole('textbox').press('Enter')
      await page.getByRole('alert').filter({ hasText: /\w/ }).waitFor()
      await page.getByRole('link', { name: 'Board', exact: true }).click()
      await page.getByRole('heading', { name: 'Data Analyst' }).waitFor()
    })
  })
})
