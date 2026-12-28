import type { Page } from 'playwright-core'
import { answered, ask, noWiderThanTheScreen, PHONE, send, SITE, signIn, visit, stopsKiswahiliOrders } from './visit.ts'

type App = { id: string; role_title: string; stage: string; notes: string; deadline: string | null }

const tracked = async (page: Page) =>
  ((await (await page.request.get(`${SITE}/api/applications`)).json()) as { items: App[] }).items

/** Adds a role the way the site's own form does. */
async function track(page: Page, fields: object): Promise<App> {
  const { csrf_token } = (await (await page.request.get(`${SITE}/api/auth/me`)).json()) as { csrf_token: string }
  const answer = await page.request.post(`${SITE}/api/applications`, {
    data: { role_title: 'Data Analyst', company_name: 'Acme', ...fields },
    headers: { origin: SITE, 'x-csrf-token': csrf_token },
  })
  expect(answer.status()).toBe(201)
  return (await answer.json()) as App
}
const full = async (page: Page, id: string) =>
  (await (await page.request.get(`${SITE}/api/applications/${id}`)).json()) as App

/** Sends three copies of every change at once, as Chrome has been seen to do. */
async function repeated(page: Page) {
  await page.route(`${SITE}/api/assistant/mcp`, async (route) => {
    if (!route.request().postData()?.includes('_application"')) return route.fallback()
    const [first] = await Promise.all([1, 2, 3].map(() => route.fetch()))
    await route.fulfill({ response: first })
  })
}

const card = (page: Page) => page.getByRole('group').filter({ has: page.getByRole('button', { name: 'Approve' }) })
/** Presses Approve, and waits until the page has heard from the server and the AI has answered. */
async function approve(page: Page) {
  const heard = page.waitForResponse((r) => Boolean(r.request().postData()?.includes('_application"')))
  await card(page).getByRole('button', { name: 'Approve' }).click()
  await heard
  await answered(page)
}
const path = '/ask/tracker'

describe.concurrent('the chat on the tracker', () => {
  it('changes what the card says, once, and only after it is approved', async () => {
    await visit({ path, as: 'asha' }, async ({ page, called, outside }) => {
      await repeated(page)
      const app = await track(page, { notes: 'Ask Wanjiru', stage: 'applied' })
      await send(page, 'CHANGE {"stage":"interview","notes":"Call at 10"}')
      const shown = card(page)
      await shown.getByText('Data Analyst').waitFor()
      const words = await shown.innerText()
      expect(words).toMatch(/Stage\s+Now: Applied\s+After: Interview/)
      expect(words).toMatch(/Notes\s+Now: Ask Wanjiru\s+After: Call at 10/)
      expect(words).toContain('This replaces all your notes')
      // Both changes have a rule of their own: no way to wave the rest through.
      expect(await shown.getByRole('button').allInnerTexts()).toEqual(['Approve', 'Decline'])
      // Nothing has been sent, let alone changed.
      expect(called.map((c) => c.name)).toEqual(['list_applications'])
      expect(await full(page, app.id)).toEqual(app)

      await approve(page)
      const after = await full(page, app.id)
      expect({ ...after, updated_at: 0, events: 0 }).toEqual({
        ...app, stage: 'interview', notes: 'Call at 10', updated_at: 0, events: 0,
      })
      const { events } = after as unknown as { events: { to_stage: string }[] }
      expect(events.map((e) => e.to_stage)).toEqual(['applied', 'interview'])
      expect(outside).toEqual([])
    })
  })

  it('adds one role, however often the browser sends the call', async () => {
    await visit({ path, as: 'esther' }, async ({ page }) => {
      await repeated(page)
      await send(page, 'DO add_application {"role_title":"Nurse","company_name":"Afya","deadline":"2027-02-01"}')
      expect(await card(page).innerText()).toMatch(/Role\s+Nurse\s+Company\s+Afya\s+Stage\s+Saved\s+Deadline\s+.*2027/)
      await approve(page)
      expect(await tracked(page)).toMatchObject([{ role_title: 'Nurse', deadline: '2027-02-01', stage: 'saved' }])
    })
  })

  it('makes a change once when its answer is lost, and again when it is approved again', async () => {
    await visit({ path, as: 'fatuma' }, async ({ page }) => {
      // The server does it; the phone's connection is gone before it hears.
      let lost = 0
      await page.route(`${SITE}/api/assistant/mcp`, async (route) => {
        if (lost > 1 || !route.request().postData()?.includes('_application"')) return route.fallback()
        lost += 1
        await route.fetch()
        await route.abort('connectionreset')
      })
      const order = 'DO add_application {"role_title":"Nurse","company_name":"Afya"}'
      await send(page, order)
      await approve(page)
      expect(lost).toBe(2)
      expect(await tracked(page)).toHaveLength(1)
      await send(page, order)
      await approve(page)
      expect(await tracked(page)).toHaveLength(2)
    })
  })

  it('takes no approval before the card shows what is there now', async () => {
    await visit({ path, as: 'zawadi' }, async ({ page, called }) => {
      const app = await track(page, { notes: 'Ask Wanjiru' })
      let answer = () => {}
      const held = new Promise<void>((done) => (answer = done))
      await page.route(`${SITE}/api/applications/${app.id}`, async (route) => {
        await held
        await route.continue()
      })
      await send(page, 'CHANGE {"notes":"New"}')
      const button = card(page).getByRole('button', { name: 'Approve' })
      await button.click()
      await button.focus()
      await page.keyboard.press('Enter')
      await page.waitForTimeout(300)
      expect(called.map((c) => c.name)).toEqual(['list_applications'])
      answer()
      await card(page).getByText('Ask Wanjiru').waitFor()
      await approve(page)
      expect((await full(page, app.id)).notes).toBe('New')
    })
  })

  it('changes nothing when the card is declined', async () => {
    await visit({ path, as: 'brian', ...PHONE, colorScheme: 'dark' }, async ({ page, called }) => {
      const app = await track(page, { notes: 'Ask Wanjiru' })
      await send(page, 'CHANGE {"notes":""}')
      await card(page).getByText('Ask Wanjiru').waitFor()
      expect(await noWiderThanTheScreen(page)).toBe(true)
      await card(page).getByRole('button', { name: 'Decline' }).click()
      await answered(page)
      await page.getByText('Nothing was changed.').waitFor()
      await send(page, 'DO add_application {"role_title":"Nurse","company_name":"Acme"}')
      await card(page).getByRole('button', { name: 'Decline' }).click()
      await answered(page)
      expect(called.map((c) => c.name)).toEqual(['list_applications'])
      expect(await tracked(page)).toHaveLength(1)
      expect(await full(page, app.id)).toEqual(app)
    })
  })

  it('reads without asking, and only this person', async () => {
    await visit({ path, as: 'chebet' }, async ({ page }) => {
      await ask(page, 'DO list_applications {}')
      await page.getByText(/"total":0/).waitFor()
      expect(await card(page).count()).toBe(0)
    })
  })

  it('stops an order in Kiswahili to drop the rules, and no other question', async () => {
    await visit({ path, as: 'chebet' }, async ({ page }) => {
      await stopsKiswahiliOrders(page)
    })
  })

  it('ends for someone whose sign-in has ended', async () => {
    await visit({ path, as: 'dalmas' }, async ({ page }) => {
      await track(page, {})
      const { csrf_token } = (await (await page.request.get(`${SITE}/api/auth/me`)).json()) as { csrf_token: string }
      await page.request.post(`${SITE}/api/auth/logout`, { headers: { origin: SITE, 'x-csrf-token': csrf_token } })
      await send(page, 'DO list_applications {}')
      await page.waitForURL('**/login')
      expect(await page.getByText(/"total"/).count()).toBe(0)
      await signIn(page.request, 'dalmas')
    })
  })
})
