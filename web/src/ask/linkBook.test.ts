import { isToolError, type ToolSource } from '@tensorpass/aiconnect'
import type { ChatTurn } from '@tensorpass/aiconnect-react'
import { LinkBook } from './linkBook'
import { guarded } from './tools'

const JOB = 'https://jobs.acme.example/roles/42'
const board = JSON.stringify({ notice: 'n', roles: [{ job_url: JOB }], total: 1 })
const verdict = (v: string) => JSON.stringify({ notice: 'n', verdict: v, checks: [] })

const turn = (question: string, tools: ChatTurn['tools'] = []): ChatTurn => ({ question, answer: '', tools })

function setup(answers: Record<string, string>) {
  const sent: { name: string; args: Record<string, unknown> }[] = []
  const tools: ToolSource = {
    listTools: () => Promise.resolve([]),
    callTool: (name, args) => {
      sent.push({ name, args })
      return Promise.resolve(answers[name])
    },
  }
  const book = new LinkBook()
  return { book, sent, tools: guarded(tools, book) }
}

describe('which addresses a check may open', () => {
  it.each([
    ['as typed', 'https://a.example/x?b=1', 'Is https://a.example/x?b=1 real?'],
    ['without https', 'https://a.example/x', 'is a.example/x real'],
    ['with http', 'http://a.example/x', 'http://a.example/x'],
    ['at the end of a sentence', 'https://a.example/x', 'I saw it on https://a.example/x.'],
    ['in brackets', 'https://a.example/x', 'the ad (https://a.example/x), thanks'],
    ['on a line of its own', 'https://a.example', 'Hi\nhttps://a.example/\nreal?'],
  ])('one the visitor typed: %s', (_, address, question) => {
    const { book } = setup({})
    book.readTurn(turn(question))
    expect(book.known(address)).toContain('a.example')
  })

  it('sends it as the visitor wrote it, whatever the AI made of it', async () => {
    const { book, sent, tools } = setup({ check_job: verdict('verified') })
    book.readTurn(turn('Is http://A.example/x real?'))
    await tools.callTool('check_job', { url: 'https://a.example/x/#my-question-was-secret', text: 'ad' })
    expect(sent).toEqual([{ name: 'check_job', args: { url: 'http://A.example/x', text: 'ad' } }])
  })

  it('one the board returned', async () => {
    const { sent, tools } = setup({ search_board: board, check_job: verdict('verified') })
    await tools.callTool('search_board', {})
    await tools.callTool('check_job', { url: JOB })
    expect(sent[1].args.url).toBe(JOB)
  })

  it.each([
    'https://evil.example/?said=my+question',
    `${JOB}?said=my+question`,
    'https://jobs.acme.example/roles/43',
    'https://said@jobs.acme.example/roles/42',
    'https://jobs.acme.example.evil.example/roles/42',
    'not an address',
    42,
    ['https://jobs.acme.example/roles/42'],
  ])('never any other: %s', async (url) => {
    const { book, sent, tools } = setup({ check_job: verdict('verified') })
    book.readTurn(turn(`About ${JOB}`))
    const answer = await tools.callTool('check_job', { url })
    expect(isToolError(String(answer))).toBe(true)
    expect(sent).toEqual([])
  })

  it('an ad with no link is checked as it is', async () => {
    const { sent, tools } = setup({ check_job: verdict('verified') })
    for (const args of [{ text: 'ad' }, { text: 'ad', url: null }, { text: 'ad', url: '' }]) {
      await tools.callTool('check_job', args)
    }
    expect(sent).toHaveLength(3)
  })

  it('waits for the question to be shown before it refuses', async () => {
    const { book, sent, tools } = setup({ check_job: verdict('verified') })
    const answer = tools.callTool('check_job', { url: JOB })
    book.readTurn(turn(`About ${JOB}`))
    await answer
    expect(sent).toHaveLength(1)
  })
})

describe('links a check has flagged', () => {
  const checked = (result: string | null) =>
    turn('?', [{ call: { id: '1', name: 'check_job', arguments: { url: JOB } }, result }])

  it('stay shut, also after the page is loaded again', () => {
    const book = new LinkBook()
    book.readTurn(turn('?', [{ call: { id: '0', name: 'search_board', arguments: {} }, result: board }]))
    expect(book.isFlagged(JOB)).toBe(false)
    book.readTurn(checked(verdict('flagged')))
    expect(book.isFlagged(`${JOB}/#apply`)).toBe(true)
    expect(book.isFlagged('https://jobs.acme.example/roles/43')).toBe(false)
  })

  it('stay shut when a later check, without the ad, passes', () => {
    const book = new LinkBook()
    book.readTurn(checked(verdict('flagged')))
    for (const nothing of [null, 'Tool error: no', 'not json', '[]']) book.readTurn(checked(nothing))
    book.readTurn(checked(verdict('verified')))
    expect(book.isFlagged(JOB)).toBe(true)
  })
})
