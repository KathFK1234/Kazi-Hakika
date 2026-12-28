import type { Page } from 'playwright-core'
import { answered, ask, noWiderThanTheScreen, PHONE, send, SITE, signIn, visit } from './visit.ts'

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

/** AI Connect 0.1.27 gives a call no key of its own (0.1.28 does), so this
 * adds one; and it sends three copies, as Chrome has been seen to do. */
async function keyedAndRepeated(page: Page) {
  await page.route(`${SITE}/api/assistant/mcp`, async (route) => {
    const body = route.request().postDataJSON() as { method: string; params: { name?: string; _meta?: object } }
    if (body.method !== 'tools/call' || !body.params.name?.endsWith('_application')) return route.fallback()
    body.params._meta = { ...body.params._meta, 'app.tensorpass/idempotencyKey': crypto.randomUUID() }
    const [first] = await Promise.all([1, 2, 3].map(() => route.fetch({ postData: body })))
    await route.fulfill({ response: first })
  })
}

const card = (page: Page) => page.getByRole('group').filter({ has: page.getByRole('button', { name: 'Approve' }) })
const path = '/ask/tracker'

describe.concurrent('the chat on the tracker', () => {
  it('changes what the card says, once, and only after it is approved', async () => {
    await visit({ path, as: 'asha' }, async ({ page, called, outside }) => {
      await keyedAndRepeated(page)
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

      await shown.getByRole('button', { name: 'Approve' }).click()
      await answered(page)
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
      await keyedAndRepeated(page)
      await send(page, 'DO add_application {"role_title":"Nurse","company_name":"Afya","deadline":"2027-02-01"}')
      expect(await card(page).innerText()).toMatch(/Role\s+Nurse\s+Company\s+Afya\s+Stage\s+Saved\s+Deadline\s+.*2027/)
      await card(page).getByRole('button', { name: 'Approve' }).click()
      await answered(page)
      expect(await tracked(page)).toMatchObject([{ role_title: 'Nurse', deadline: '2027-02-01', stage: 'saved' }])
    })
  })

  it('changes nothing when a call has no key', async () => {
    await visit({ path, as: 'fatuma' }, async ({ page }) => {
      await send(page, 'DO add_application {"role_title":"Nurse","company_name":"Afya"}')
      await card(page).getByRole('button', { name: 'Approve' }).click()
      await answered(page)
      await page.getByText(/Nothing was changed: this call came without its key/).first().waitFor()
      expect(await tracked(page)).toEqual([])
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

  it('does nothing for someone who has signed out elsewhere', async () => {
    await visit({ path, as: 'dalmas' }, async ({ page }) => {
      await track(page, {})
      const { csrf_token } = (await (await page.request.get(`${SITE}/api/auth/me`)).json()) as { csrf_token: string }
      await page.request.post(`${SITE}/api/auth/logout`, { headers: { origin: SITE, 'x-csrf-token': csrf_token } })
      await send(page, 'DO list_applications {}')
      await page.getByRole('alert').filter({ hasText: /\w/ }).waitFor()
      expect(await page.getByText(/"total"/).count()).toBe(0)
      await signIn(page.request, 'dalmas')
    })
  })
})
