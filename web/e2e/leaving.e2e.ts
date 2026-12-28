import type { Page } from 'playwright-core'
import { answered, ask, send, SITE, signIn, visit } from './visit.ts'

// On a computer people share: nothing one person said to the chat on their
// tracker may be there for the next.

const path = '/ask/tracker'
const SAID = 'My salary secret is 4711'

/** Everything the browser keeps for the site that a page can read. */
const kept = (page: Page) =>
  page.evaluate(async () => {
    const items = [sessionStorage, localStorage].flatMap((s) => Object.entries(s).flat())
    const databases = (await indexedDB.databases()).map((d) => d.name)
    return JSON.stringify([items, databases, await caches.keys(), document.cookie, history.state])
  })
const shown = (page: Page) => page.evaluate(() => document.documentElement.innerHTML)

async function nothingOf(page: Page) {
  expect(await shown(page)).not.toContain('4711')
  expect(await kept(page)).not.toContain('4711')
}

const signOut = async (page: Page) => {
  await page.getByRole('link', { name: /profile/i }).first().click()
  await page.getByRole('main').getByRole('button', { name: 'Sign out' }).click()
  await page.getByRole('link', { name: 'Create account' }).first().waitFor()
}

async function signInOnThePage(page: Page, handle: string) {
  await page.goto(`${SITE}/login`)
  await page.getByLabel('Email').fill(`${handle}@example.com`)
  await page.getByLabel('Password', { exact: true }).fill('correct horse battery') // pragma: allowlist secret
  await page.getByRole('main').getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('link', { name: 'Applications' }).first().waitFor()
}

describe.concurrent('leaving the chat on the tracker', () => {
  it('leaves nothing for the next person, on Back or in the tab', async () => {
    await visit({ path, as: 'imani' }, async ({ page }) => {
      await ask(page, `DO list_applications {} `)
      await send(page, SAID)
      await answered(page)
      await page.getByText(SAID).first().waitFor()
      await signOut(page)
      await nothingOf(page)
      // Back through every page of that person's: the chat's address too.
      for (let i = 0; i < 2; i += 1) {
        await page.goBack()
        await nothingOf(page)
      }
      await page.goto(`${SITE}${path}`)
      await page.waitForURL('**/login')
      await nothingOf(page)

      await signInOnThePage(page, 'juma')
      await nothingOf(page)
      await page.goto(`${SITE}${path}`)
      await page.getByRole('textbox').waitFor()
      await nothingOf(page)
    })
  })

  it('leaves nothing in a tab that was closed without signing out and is opened again', async () => {
    await visit({ path, as: 'tatu' }, async ({ page }) => {
      await send(page, SAID)
      await answered(page)
      // The tab keeps it for this person: it is there again after a reload.
      await page.reload()
      await page.getByText(SAID).first().waitFor()
      const asLeft = await page.evaluate(() => ({ ...sessionStorage }))
      expect(JSON.stringify(asLeft)).toContain('4711')
      await page.close({ runBeforeUnload: false })

      await signIn(page.context().request, 'umi')
      await Promise.all(
        [path, '/ask', '/board'].map(async (at) => {
          const again = await page.context().newPage()
          await again.goto(`${SITE}/theme.js`)
          await again.evaluate((items) => Object.assign(sessionStorage, items), asLeft)
          await again.goto(`${SITE}${at}`)
          await again.getByText('Profile').first().waitFor()
          if (at !== '/board') await again.getByRole('textbox').waitFor()
          await again.waitForFunction(() => !JSON.stringify({ ...sessionStorage }).includes('4711'))
          await nothingOf(again)
        }),
      )
    })
  })

  it('takes it out of every open tab, with a change that was waiting', async () => {
    await visit({ path, as: 'kamau' }, async ({ page }) => {
      await send(page, `DO add_application {"role_title":"Nurse","company_name":"Afya","notes":"${SAID}"}`)
      await page.getByRole('button', { name: 'Approve' }).waitFor()
      const other = await page.context().newPage()
      await other.goto(`${SITE}/applications`)
      await signOut(other)
      await page.waitForURL('**/login')
      // The answer that was cut short is kept a last time as it stops; it goes too.
      await page.waitForTimeout(500)
      await nothingOf(page)
      await signInOnThePage(other, 'lulu')
      // The first tab follows, as the new person, with none of it.
      await page.waitForFunction(() => document.body.innerText.includes('lulu'))
      await nothingOf(page)
      const theirs = await (await other.request.get(`${SITE}/api/applications`)).json()
      expect(theirs).toMatchObject({ total: 0 })
    })
  })

  it("never makes one person's change in another's tracker", async () => {
    await visit({ path, as: 'mumbi' }, async ({ page }) => {
      await send(page, 'DO add_application {"role_title":"Nurse","company_name":"Afya"}')
      const approve = page.getByRole('button', { name: 'Approve' })
      await approve.waitFor()
      // Someone else signs in without this tab hearing of it.
      await signIn(page.request, 'njeri')
      await approve.click()
      await page.waitForFunction(() => document.body.innerText.includes('njeri'))
      expect(await page.getByText('Afya').count()).toBe(0)
      expect(await (await page.request.get(`${SITE}/api/applications`)).json()).toMatchObject({ total: 0 })
    })
  })

  it('is gone from the copy a browser keeps for the Back button', async () => {
    await visit({ path, as: 'otieno' }, async ({ page }) => {
      await send(page, SAID)
      await answered(page)
      const was = await page.evaluate(() => {
        window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))
        return document.body.innerText
      })
      expect(was).not.toContain('4711')
      // Back, and someone else has signed in since.
      await signIn(page.request, 'njeri')
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })))
      await page.getByRole('textbox').waitFor()
      await page.waitForFunction(() => !JSON.stringify({ ...sessionStorage }).includes('4711'))
      await nothingOf(page)
    })
  })

  it('stays away after Back until the server has said who is signed in', async () => {
    await visit({ path, as: 'otieno' }, async ({ page }) => {
      await send(page, SAID)
      await answered(page)
      await page.context().setOffline(true)
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true })))
      const asked = page.waitForEvent('requestfailed', (request) => request.url().endsWith('/api/auth/me'))
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })))
      await asked
      await page.waitForTimeout(300)
      expect(await page.evaluate(() => document.body.innerText)).not.toContain('4711')
      // The network is back, and it is still them.
      await page.context().setOffline(false)
      await page.waitForFunction(() => document.body.innerText.includes('4711'))
    })
  })

  it('and the page about the board starts empty too', async () => {
    await visit({ path: '/ask', as: 'hamisi' }, async ({ page }) => {
      await send(page, SAID)
      await answered(page)
      expect(await kept(page)).toContain('4711')
      await signOut(page)
      await page.waitForFunction(() => !JSON.stringify({ ...sessionStorage }).includes('4711'))
      await page.goto(`${SITE}/ask`)
      await page.getByRole('textbox').waitFor()
      await nothingOf(page)
    })
  })
})
