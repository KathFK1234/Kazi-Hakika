// Only a real browser knows of a half-typed date: jsdom has to be told of one.
import { SITE, visit } from './visit.ts'

it('keeps a saved date when its new one is only half typed, and says so on every press', async () => {
  await visit({ as: 'malaika', ai: false }, async ({ page }) => {
    await page.goto(`${SITE}/applications/new`)
    await page.getByLabel('Role title').fill('Data Analyst')
    await page.getByLabel('Company').fill('Acme')
    await page.getByLabel('Deadline').fill('2030-05-20')
    await page.getByRole('button', { name: /Add|Save/ }).first().click()
    await page.getByRole('link', { name: 'Data Analyst' }).first().click()

    const sent: string[] = []
    page.on('request', (r) => r.method() === 'PATCH' && sent.push(r.url()))
    const deadline = page.getByLabel('Deadline')
    const save = page.getByRole('button', { name: 'Save' })
    await deadline.focus()
    await page.keyboard.press('Backspace') // empties the day or the month, and leaves the rest
    for (let press = 0; press < 2; press++) {
      await save.click()
      await page.getByText('Finish the date or clear it.').waitFor()
      expect(await deadline.evaluate((el) => el === document.activeElement)).toBe(true)
    }
    expect(sent).toEqual([])

    await deadline.fill('2030-06-01')
    const saved = page.waitForResponse((r) => r.request().method() === 'PATCH')
    await save.click()
    expect((await saved).status()).toBe(200)

    await page.getByRole('link', { name: 'Data Analyst' }).first().click()
    await page.getByText('Applied date, salary and tags').click()
    // The browser's own calendar stops at today in Kenya.
    const today = new Date(Date.now() + 3 * 3_600_000).toISOString().slice(0, 10)
    expect(await page.getByLabel('Applied on').getAttribute('max')).toBe(today)
    await page.getByLabel('Applied on').fill('2030-01-01')
    await save.click()
    await page.getByText(/The date you applied can't be in the future/).waitFor()
  })
})
