import { SITE, visit } from './visit.ts'

const WRONG = /Resend|Nothing is used for tracking|Page not found/

it('/privacy never shows a wrong statement while /api/meta is slow, and says so when it fails', async () => {
  await visit({ ai: false }, async ({ page }) => {
    // Everything the page ever says, however briefly.
    await page.addInitScript(() => {
      const said: string[] = []
      Object.assign(window, { said })
      new MutationObserver(() => said.push(document.querySelector('main')?.textContent ?? '')).observe(document, { childList: true, subtree: true, characterData: true })
    })
    const said = () => page.evaluate(() => (window as unknown as { said: string[] }).said.join('\n'))
    await page.route('**/api/meta', async (route) => {
      await new Promise((later) => setTimeout(later, 1500))
      await route.continue()
    })
    await page.goto(`${SITE}/privacy`)
    await page.getByText('Loading…').waitFor()
    await page.getByText(/sends our emails/).waitFor()
    await page.getByRole('heading', { name: /chat/i }).first().waitFor()
    expect(await said()).not.toMatch(/Nothing is used for tracking/)

    await page.unroute('**/api/meta')
    await page.route('**/api/meta', (route) => route.fulfill({ status: 503, json: { detail: 'Busy.' } }))
    for (const path of ['/privacy', '/ask']) {
      await page.goto(SITE + path)
      await page.getByRole('button', { name: 'Try again' }).waitFor()
      expect(await said()).not.toMatch(WRONG)
    }
    await page.unroute('**/api/meta')
    await page.getByRole('button', { name: 'Try again' }).click()
    await page.getByRole('heading', { level: 1, name: /^Ask / }).waitFor()
  })
})
