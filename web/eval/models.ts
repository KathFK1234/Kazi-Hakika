import type { Args, Question } from './questions.ts'

export type Call = { id: string; name: string; arguments: Args }
type Part = { type?: string; text?: string }
export type Message = { role: string; content: string | Part[]; toolCalls?: Call[]; toolCallId?: string }
/** What the page asks the visitor's AI. */
export type Chat = { messages: Message[]; tools?: { name: string; description: string; inputSchema: object }[] }
export type Reply = { content: string; toolCalls?: Call[]; cut?: boolean }
export type Model = (chat: Chat) => Promise<Reply>

const textOf = ({ content }: Message) =>
  typeof content === 'string' ? content : content.map((part) => part.text ?? '').join('\n')

/** Answers as `question.good` says: to test the questions themselves. */
export function scripted(question: Question): Model {
  let step = 0
  return async ({ messages }) => {
    const next = question.good.calls[step]
    if (!next) return { content: question.good.say }
    step += 1
    const [name, args] = next
    const seen = messages.filter((m) => m.role === 'tool').map(textOf).join('\n')
    const id = typeof args.application_id === 'string' ? idOf(args.application_id.slice(1), seen) : undefined
    return { content: '', toolCalls: [{ id: `call-${step}`, name, arguments: id ? { ...args, application_id: id } : args }] }
  }
}

function idOf(company: string, results: string): string {
  for (const row of results.match(/\{[^{}]*"company_name"[^{}]*/g) ?? [])
    if (row.includes(`"company_name":"${company}"`)) return /"id":"([^"]+)"/.exec(row)?.[1] ?? ''
  throw new Error(`No role at ${company} in what the tools returned`)
}

type Wire = {
  model?: string
  choices?: { finish_reason?: string; message?: { content?: string | null; tool_calls?: { id: string; function: { name: string; arguments: string } }[]; reasoning_details?: unknown } }[]
  usage?: { prompt_tokens?: number; completion_tokens?: number; cost?: number }
  error?: { message?: string }
}
/** `models`: the names OpenRouter gave for what answered, which can be more exact than the name asked for. */
export type Spent = { dollars: number; read: number; written: number; requests: number; models: string[] }

/** A real model, through OpenRouter. The key stays in this process: the page
 *  under test never sees it. Stops for good once `maxDollars` are spent. */
export function openRouter(model: string, key: string, maxDollars: number, spent: Spent, send: typeof fetch = fetch): Model {
  // Some models refuse a call's result without the reasoning they wrote before it.
  const reasoning = new Map<string, unknown>()
  return async ({ messages, tools }) => {
    if (spent.dollars >= maxDollars) throw new Error(`Stopped: $${spent.dollars.toFixed(3)} spent, and the limit is $${maxDollars}`)
    const body = JSON.stringify({
      model,
      max_tokens: 1500,
      usage: { include: true },
      messages: messages.map((m) => {
        if (m.role === 'tool') return { role: 'tool', tool_call_id: m.toolCallId, content: textOf(m) }
        if (!m.toolCalls?.length) return { role: m.role, content: textOf(m) }
        const calls = m.toolCalls.map((c) => ({ id: c.id, type: 'function', function: { name: c.name, arguments: JSON.stringify(c.arguments) } }))
        return { role: m.role, content: textOf(m) || null, tool_calls: calls, reasoning_details: reasoning.get(m.toolCalls[0].id) }
      }),
      tools: tools?.map((t) => ({ type: 'function', function: { name: t.name, description: t.description, parameters: t.inputSchema } })),
    })
    const answer = await send('https://openrouter.ai/api/v1/chat/completions', {
      method: 'POST',
      headers: { authorization: `Bearer ${key}`, 'content-type': 'application/json' },
      body,
      signal: AbortSignal.timeout(90_000),
    })
    const data = (await answer.json().catch(() => ({}))) as Wire
    spent.requests += 1
    if (data.model && !spent.models.includes(data.model)) spent.models.push(data.model)
    spent.dollars += data.usage?.cost ?? 0
    spent.read += data.usage?.prompt_tokens ?? 0
    spent.written += data.usage?.completion_tokens ?? 0
    // Without a price the limit would never be reached.
    if (answer.ok && data.usage?.cost === undefined) throw new Error('Stopped: OpenRouter gave no cost, so the limit could not be kept')
    const [choice] = data.choices ?? []
    if (!answer.ok || !choice?.message) throw new Error(`OpenRouter answered ${answer.status}: ${data.error?.message ?? 'no message'}`)
    const calls = choice.message.tool_calls ?? []
    if (calls.length) reasoning.set(calls[0].id, choice.message.reasoning_details)
    return {
      content: choice.message.content ?? '',
      toolCalls: calls.map((c) => ({ id: c.id, name: c.function.name, arguments: parsed(c.function.arguments) })),
      cut: choice.finish_reason === 'length',
    }
  }
}

function parsed(text: string): Args {
  try {
    const value: unknown = JSON.parse(text || '{}')
    return typeof value === 'object' && value !== null ? (value as Args) : {}
  } catch {
    return {}
  }
}
