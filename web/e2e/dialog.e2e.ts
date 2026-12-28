import { PHONE, SITE, visit } from './visit.ts'

it.each([
  ['a laptop', { viewport: { width: 1280, height: 800 } }],
  ['a phone', PHONE],
])('asks in the middle of the window on %s, keeps the focus, and Escape means no', async (_, size) => {
  await visit({ ...size, as: 'subira', ai: false }, async ({ page }) => {
    await page.goto(`${SITE}/applications/new`)
    await page.getByLabel('Role title').fill('Data Analyst')
    await page.getByLabel('Company').fill('Acme')
    await page.getByRole('button', { name: /Add|Save/ }).first().click()
    await page.getByRole('link', { name: 'Data Analyst' }).first().click()
    const remove = page.getByRole('button', { name: 'Delete' })
    await remove.click()
    const dialog = page.getByRole('alertdialog', { name: 'Delete this application?' })
    const at = (await dialog.boundingBox())!
    const clientWidth = await page.evaluate(() => document.documentElement.clientWidth)
    expect(Math.abs(at.x * 2 + at.width - clientWidth)).toBeLessThan(20)
    // Where it settles, not where it comes in from.
    await page.waitForFunction(() => {
      const { top, bottom } = document.querySelector('dialog')!.getBoundingClientRect()
      return Math.abs(top + bottom - window.innerHeight) < 3
    })
    const focused = () => page.evaluate(() => document.activeElement?.textContent)
    // What changes nothing is what Enter would press.
    expect(await focused()).toBe('Cancel')
    await page.keyboard.press('Escape')
    await dialog.waitFor({ state: 'detached' })
    expect(await focused()).toBe('Delete')
    await remove.click()
    await dialog.getByRole('button', { name: 'Delete' }).click()
    await page.getByRole('heading', { name: 'My applications' }).waitFor()
    expect(await page.getByRole('link', { name: 'Data Analyst' }).count()).toBe(0)
  })
})
