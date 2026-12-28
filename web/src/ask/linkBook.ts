import { isToolError } from '@tensorpass/aiconnect'
import type { ChatTurn } from '@tensorpass/aiconnect-react'
import type { CheckerResult } from '../api'

/** Two ways to write one page compare alike. Null if it's no web address. */
function pageOf(address: string): string | null {
  const text = address.trim()
  try {
    const url = new URL(/^https?:\/\//i.test(text) ? text : `https://${text}`)
    if (!url.hostname.includes('.') || url.username || url.password) return null
    return url.host + url.pathname.replace(/\/$/, '') + url.search
  } catch {
    return null
  }
}

/** The web addresses in what someone typed, with or without https://. */
function addressesIn(text: string): string[] {
  const whole = text.match(/https?:\/\/[^\s<>"'`]+/gi) ?? []
  const words = text.split(/[\s<>"'`]+/)
  return [...whole, ...words].map((word) => word.replace(/^[([{*_]+|[)\]}*_.,;:!?]+$/g, '')).filter(Boolean)
}

export type Found = { roles: { job_url: string }[]; message?: string }
type Linked = { job_url: string | null }
type Tracked = { applications?: Linked[]; application?: Linked }
export type Checked = CheckerResult & { checked_site: string | null }

/** A tool's result as data, or null if it isn't one (a failure, say). */
export function resultData<T>(result: string | null): T | null {
  if (result === null || isToolError(result)) return null
  try {
    const data: unknown = JSON.parse(result)
    return typeof data === 'object' && data !== null ? (data as T) : null
  } catch {
    return null
  }
}

/**
 * The links of one conversation. A check may open only an address the visitor
 * typed, or the board or their tracker returned: an ad with instructions planted in it could
 * otherwise have the AI put what was said here into an address, and our server
 * would visit it. A link a check flagged is never opened from the chat, even if
 * the board had returned it.
 */
export class LinkBook {
  // From the page to the address as it was typed or returned.
  readonly #known = new Map<string, string>()
  readonly #flagged = new Set<string>()

  add(address: string): void {
    const page = pageOf(address)
    if (page === null || this.#known.has(page)) return
    this.#known.set(page, /^https?:\/\//i.test(address.trim()) ? address.trim() : `https://${address.trim()}`)
  }

  /** The address as the visitor or the board wrote it, never as the AI did. */
  known(address: string): string | null {
    const page = pageOf(address)
    return page === null ? null : (this.#known.get(page) ?? null)
  }

  isFlagged(address: string): boolean {
    const page = pageOf(address)
    return page !== null && this.#flagged.has(page)
  }

  /** What a tool was asked and returned. */
  readResult(tool: string, args: Record<string, unknown>, result: string | null): void {
    if (tool === 'search_board') {
      for (const role of resultData<Found>(result)?.roles ?? []) this.add(role.job_url)
    } else if (tool.endsWith('_application') || tool.endsWith('_applications') || tool === 'upcoming_deadlines') {
      const mine = resultData<Tracked>(result)
      for (const app of [...(mine?.applications ?? []), mine?.application]) if (app?.job_url) this.add(app.job_url)
    } else if (tool === 'check_job' && typeof args.url === 'string') {
      const page = pageOf(args.url)
      // For good: the same link checked again without the ad's text can pass.
      if (page !== null && resultData<Checked>(result)?.verdict === 'flagged') this.#flagged.add(page)
    }
  }

  /** What the visitor sends, before the AI reads it. */
  readQuestion(text: string): void {
    addressesIn(text).forEach((address) => this.add(address))
  }

  /** A turn that has ended: how a conversation kept from before a reload comes back. */
  readTurn(turn: ChatTurn): void {
    this.readQuestion(turn.question)
    for (const { call, result } of turn.tools) this.readResult(call.name, call.arguments, result)
  }
}
