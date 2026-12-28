import page from '../index.html?raw'
import icon from '../public/favicon.svg?raw'
import styles from './styles.css?raw'

// That each file is there, served as an image and the right size: tests/test_frontend_serving.py.
describe('the site icon', () => {
  it('is linked from the page', () => {
    const links = [...page.matchAll(/<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"/g)]
    expect(links.map((m) => m[1])).toEqual(['/favicon.ico', '/favicon.svg', '/apple-touch-icon.png'])
  })

  it("is drawn in the site's own blue", () => {
    const accent = /--accent: (#[0-9a-f]{6});/.exec(styles)?.[1]
    expect(accent).toBeDefined()
    expect(icon).toContain(`fill="${accent}"`)
  })
})
