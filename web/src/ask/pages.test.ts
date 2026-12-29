import { validateAnswer } from '@tensorpass/aiconnect/guards'
import app from '../App.tsx?raw'
import { guardsFor } from './guards'
import { PROMPT } from './prompt'
import { TRACKER_PROMPT } from './trackerChat'

// AI Connect tells the AI to link every page it names. Told of a page without
// its address, an AI made one up, and the guard then kept its whole answer back.
const shown = (answer: string) => validateAnswer(answer, { policy: guardsFor('jobs'), origin: 'https://site.example' }).ok

describe.each([['the board chat', PROMPT], ['the tracker chat', TRACKER_PROMPT]])('%s', (_, prompt) => {
  const links = [...prompt.matchAll(/\[([^\]]+)\]\(([^)]+)\)/g)]

  it('is given the address of each page it may send people to', () => {
    expect(links.map(([, title, address]) => [title, address])).toEqual([['the Board', '/board'], ['Is this job real?', '/check']])
    for (const [link, , address] of links) {
      expect(app).toContain(`path="${address}"`)
      expect(shown(`Usilipe. Angalia ${link}.`)).toBe(true)
    }
  })

  it('names neither page without its address', () => {
    const rest = links.reduce((text, [link]) => text.replace(link, ''), prompt)
    expect(rest).not.toMatch(/Board page|the Board\b|Is this job real/)
  })
})

it('still keeps back an address the AI made up for them', () => {
  expect(shown('Angalia [Is this job real?](https://kazihakika.example/check).')).toBe(false)
})
