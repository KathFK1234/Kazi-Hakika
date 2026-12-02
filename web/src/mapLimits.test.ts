import { tidy } from './map'

it('cuts a long label between characters, never through one', () => {
  const label = 'x' + '😀'.repeat(79)
  expect(tidy(label)).toBe(label)
  expect(tidy('😀'.repeat(90))).toBe('😀'.repeat(80))
  expect(tidy('x' + '😀'.repeat(90))).toBe('x' + '😀'.repeat(79))
})
