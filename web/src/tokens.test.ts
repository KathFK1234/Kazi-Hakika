import styles from './styles.css?raw'

// The two themes are worked out by hand, so these keep them readable: text at
// 4.5:1 and what you press or follow with your eye at 3:1 (WCAG 2.2 AA).
type Theme = Record<string, string>
const blockAt = (start: string): Theme => {
  const from = styles.indexOf(start)
  expect(from).toBeGreaterThan(-1)
  const block = styles.slice(from, styles.indexOf('}', from))
  return Object.fromEntries([...block.matchAll(/--([\w-]+): ([^;]+);/g)].map((m) => [m[1], m[2]]))
}
const LIGHT = blockAt(':root {')
const DARK = blockAt(":root[data-theme='dark'] {")
const DEVICE_DARK = blockAt(":root:not([data-theme='light']) {")

function light(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
function contrast(a: string, b: string): number {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

const GROUNDS = ['bg', 'surface', 'surface-2']
const STAGES = ['saved', 'applied', 'screening', 'interview', 'offer', 'rejected', 'withdrawn']
const on = (names: string[], grounds: string[]) => names.flatMap((name) => grounds.map((ground) => [name, ground]))
const TEXT = [
  ...on(['text', 'muted', 'accent', 'danger', 'ok', 'warn'], GROUNDS),
  ...on(['text', 'accent'], ['accent-soft', 'sky-1', 'sky-2']),
  ...on(['text'], ['danger-soft', 'warn-soft', 'ok-soft', 'sun']),
  ['danger', 'danger-soft'],
  ['danger', 'accent-soft'],
  ['warn', 'warn-soft'],
  ['ok', 'ok-soft'],
  ['accent-text', 'accent'],
  ['bg', 'text'],
]
const SEEN = [...on(['control-border', 'focus', ...STAGES], GROUNDS), ...on(['focus'], ['accent-soft', 'sky-2'])]

describe.each([
  ['morning', LIGHT],
  ['dusk', DARK],
])('the %s theme', (_, theme) => {
  it.each(TEXT)('%s can be read on %s', (name, ground) => {
    expect(contrast(theme[name], theme[ground])).toBeGreaterThanOrEqual(4.5)
  })
  it.each(SEEN)('%s can be made out on %s', (name, ground) => {
    expect(contrast(theme[name], theme[ground])).toBeGreaterThanOrEqual(3)
  })
})

it('keeps the promise under the hills readable in both themes', () => {
  for (const theme of [LIGHT, DARK]) expect(contrast('#fff3e6', theme['hill-4'])).toBeGreaterThanOrEqual(4.5)
})

it('is the same dusk whether the device or the person asked for it', () => {
  expect(DEVICE_DARK).toEqual(DARK)
  expect(Object.keys(DARK).filter((name) => !(name in LIGHT))).toEqual([])
})

it('names every colour once: nothing below the themes has one of its own', () => {
  const rules = styles.slice(styles.indexOf('@font-face'))
  // The line on the ground before the hills, which is dark in both themes.
  expect(rules.match(/#[0-9a-f]{3,8}\b|\brgba?\(|\bhsl/gi)).toEqual(['#fff3e6'])
})
