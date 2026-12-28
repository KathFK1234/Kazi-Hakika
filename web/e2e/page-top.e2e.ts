import { visit } from './visit.ts'

it('shows a new page from its top, with nothing under the bar', async () => {
  await visit({ viewport: { width: 1200, height: 560 }, ai: false }, async ({ page }) => {
    const top = () => page.evaluate(() => scrollY)
    const nav = page.getByRole('navigation', { name: 'Main' })
    await page.evaluate(() => scrollTo(0, 9999))
    expect(await top()).toBeGreaterThan(50)
    for (const [link, heading] of [
      ['Check a job', 'Is this job real?'],
      ['Board', 'Board'],
    ]) {
      await nav.getByRole('link', { name: link, exact: true }).click()
      await page.getByRole('heading', { level: 1, name: heading }).waitFor()
      await page.waitForFunction(() => document.activeElement?.id === 'main')
      expect(await top()).toBe(0)
      await page.evaluate(() => scrollTo(0, 9999))
    }

    // Going back up the page by keyboard, the focus never hides under the bar.
    await page.locator('footer a').last().focus()
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press('Shift+Tab')
      const covered = await page.evaluate(() => {
        const at = document.activeElement
        const bar = document.querySelector('.visitor-bar')!
        return at?.closest('main') && at.id !== 'main' ? at.getBoundingClientRect().top < bar.getBoundingClientRect().bottom : false
      })
      expect(covered).toBe(false)
    }
  })
})
