import { useId } from 'react'
import type { BoardStatus, Check, CheckResult } from '../api'

// Every result is shown as a word and a symbol, never by colour alone.
const RESULT: Record<CheckResult, { word: string; symbol: string }> = {
  pass: { word: 'Pass', symbol: '✓' },
  warn: { word: 'Warning', symbol: '!' },
  flag: { word: 'Red flag', symbol: '✕' },
  unknown: { word: "Couldn't check", symbol: '?' },
  skip: { word: 'Not checked', symbol: '–' },
}

// Red flags first, then warnings, so the important lines come first.
const ORDER: CheckResult[] = ['flag', 'warn', 'unknown', 'skip', 'pass']

/** `title` is shown above the list, and names it for a screen reader. */
export function CheckList({ checks, notes = [], title }: { checks: Check[]; notes?: string[]; title?: string }) {
  const id = useId()
  const sorted = [...checks].sort((a, b) => ORDER.indexOf(a.result) - ORDER.indexOf(b.result))
  const list = (
    <ul className="checks" aria-labelledby={title && id}>
      {sorted.map((c) => (
        <li key={c.id} className={`check-item check-${c.result}`}>
          <span className="check-result">
            <span aria-hidden="true">{RESULT[c.result].symbol}</span> {RESULT[c.result].word}
          </span>
          <span className="check-text">
            <strong>{c.label}.</strong> {c.detail}
          </span>
        </li>
      ))}
      {notes.map((note) => (
        <li key={note} className="check-item">
          <span className="check-result">
            <span aria-hidden="true">i</span> Note
          </span>
          <span className="check-text">{note}.</span>
        </li>
      ))}
    </ul>
  )
  if (!title) return list
  return (
    <>
      <p>
        <strong id={id}>{title}</strong>
      </p>
      {list}
    </>
  )
}

const STATUS: Record<BoardStatus, { label: string; tone: string; symbol: string }> = {
  verified: { label: 'Verified', tone: 'ok', symbol: '✓' },
  unverified: { label: 'Unverified', tone: 'warn', symbol: '!' },
  flagged: { label: 'Flagged: likely scam', tone: 'danger', symbol: '✕' },
  hidden: { label: 'Hidden', tone: 'warn', symbol: '–' },
  archived: { label: 'Archived', tone: 'muted', symbol: '–' },
}

export function StatusBadge({ status, pending = false }: { status: BoardStatus; pending?: boolean }) {
  if (pending) return <span className="badge warn">Waiting for review</span>
  const s = STATUS[status]
  return (
    <span className={`badge ${s.tone}`}>
      <span aria-hidden="true">{s.symbol}</span> {s.label}
    </span>
  )
}
