import type { BoardRole, Check } from './api'

export const VERDICT_TITLE = {
  flagged: 'Likely a scam',
  unverified: 'Not confirmed',
  verified: 'Checks passed',
} as const

/** "3 warnings, 1 red flag", for a collapsed check list's summary. */
export function checkSummary(checks: Check[]): string {
  const flags = checks.filter((c) => c.result === 'flag').length
  const warns = checks.filter((c) => c.result === 'warn').length
  const parts = []
  if (flags) parts.push(`${flags} red flag${flags === 1 ? '' : 's'}`)
  if (warns) parts.push(`${warns} warning${warns === 1 ? '' : 's'}`)
  return parts.length ? parts.join(', ') : 'no warnings'
}

/** The same for a role on the board: what a moderator confirmed didn't pass by itself. */
export function roleCheckSummary({ checks, confirmed_by_moderator }: BoardRole): string {
  if (!confirmed_by_moderator || checks.some((c) => c.result === 'flag')) return checkSummary(checks)
  const open = checks.filter((c) => c.result !== 'pass').length
  return open ? `confirmed by a moderator, ${open} not verified automatically` : 'confirmed by a moderator'
}

/** Why the website lookups were skipped this time. */
export function pausedText(reason: 'limit' | 'busy' | null | undefined): string {
  return reason === 'limit'
    ? "You've run many checks this hour, so the website lookups were skipped this time."
    : 'Many checks are running right now, so the website lookups were skipped this time. Try again in a minute.'
}
