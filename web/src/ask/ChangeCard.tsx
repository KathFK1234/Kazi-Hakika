import type { ToolCall } from '@tensorpass/aiconnect'
import { useEffect, useState } from 'react'
import { api, STAGE_LABELS, type ApplicationDetail, type Stage } from '../api'
import { formatDate } from '../dates'
import { Loading } from '../components/Loading'

// In the order the card shows them. Anything else a call holds is shown by its
// own name, so nothing is approved unseen.
const LABELS: Record<string, string> = {
  role_title: 'Role',
  company_name: 'Company',
  job_url: 'Job link',
  stage: 'Stage',
  applied_on: 'Applied on',
  deadline: 'Deadline',
  salary_note: 'Pay',
  notes: 'Notes',
}

// What an update can wipe, in words.
const CLEARED: Record<string, string> = {
  job_url: 'job link',
  applied_on: 'date you applied',
  deadline: 'deadline',
  salary_note: 'pay',
}

// Characters that draw nothing, or turn the reading order around, could hide
// words from the person who approves them, so their code is shown. What joins
// letters and emoji stays.
const HIDDEN = /(?![\u200c\u200d\p{Variation_Selector}])[\p{Default_Ignorable_Code_Point}\p{Zl}\p{Zp}]/gu
const inSight = (text: string) =>
  text.replace(HIDDEN, (c) => `[U+${(c.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, '0')}]`)

const shown = (field: string, value: unknown) => inSight(inWords(field, value))

function inWords(field: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return 'nothing'
  if (typeof value !== 'string') return JSON.stringify(value)
  if (field === 'stage') return STAGE_LABELS[value as Stage] ?? value
  if ((field === 'deadline' || field === 'applied_on') && /^\d{4}-\d{2}-\d{2}$/.test(value)) return formatDate(value)
  return value
}

function fieldsOf(args: Record<string, unknown>): string[] {
  const known = Object.keys(LABELS).filter((field) => field in args)
  return [...known, ...Object.keys(args).filter((field) => !(field in LABELS) && field !== 'application_id')]
}

/** What an approval card says will happen, in the site's words, not the AI's. */
export function ChangeCard({ call }: { call: ToolCall }) {
  return call.name === 'update_application' ? <Update args={call.arguments} /> : <Add args={call.arguments} />
}

function Add({ args }: { args: Record<string, unknown> }) {
  const stage = args.stage ?? 'saved'
  const all: Record<string, unknown> = { ...args, stage }
  return (
    <>
      <dl className="change">
        {fieldsOf(all)
          .filter((field) => shown(field, all[field]) !== 'nothing')
          .map((field) => (
            <div key={field}>
              <dt>{LABELS[field] ?? field}</dt>
              <dd>{shown(field, all[field])}</dd>
            </div>
          ))}
      </dl>
      {stage === 'applied' && !args.applied_on && <AppliedToday />}
      <Future on={args.applied_on} />
    </>
  )
}

function Update({ args }: { args: Record<string, unknown> }) {
  const id = typeof args.application_id === 'string' ? args.application_id : ''
  // undefined while it loads; null if it can't be read.
  const [now, setNow] = useState<ApplicationDetail | null | undefined>(undefined)
  useEffect(() => {
    let active = true
    const look = () =>
      api.getApplication(id).then(
        (app) => active && setNow(app),
        () => active && setNow(null),
      )
    // Back from another tab: the role may have been changed there meanwhile.
    const again = () => {
      if (document.visibilityState !== 'visible') return
      setNow(undefined)
      void look()
    }
    void look()
    document.addEventListener('visibilitychange', again)
    return () => {
      active = false
      document.removeEventListener('visibilitychange', again)
    }
  }, [id])

  // data-unseen: Approve waits until the person can see what is there now (Chat.tsx).
  if (now === undefined) {
    return (
      <div data-unseen>
        <Loading>Looking up the role…</Loading>
      </div>
    )
  }
  if (now === null) {
    return <p role="alert" data-unseen>We couldn&apos;t find this role in your tracker, so decline this and check there.</p>
  }
  const before = now as unknown as Record<string, unknown>
  // Easy to miss as one word in a list, and some AIs send null for what they
  // mean to leave alone.
  const removed = Object.keys(CLEARED).filter(
    (field) => field in args && shown(field, args[field]) === 'nothing' && shown(field, before[field]) !== 'nothing',
  )
  return (
    <>
      <p>
        <strong>{inSight(now.role_title)}</strong> at {inSight(now.company_name)}
      </p>
      <dl className="change">
        {fieldsOf(args).map((field) => {
          const [from, to] = [shown(field, before[field]), shown(field, args[field])]
          return (
            <div key={field}>
              <dt>{LABELS[field] ?? field}</dt>
              {from === to ? (
                <dd>{to} (no change)</dd>
              ) : (
                <dd>
                  <span className="change-from">
                    <span className="change-side">Now:</span> {from}
                  </span>
                  <span className="change-to">
                    <span className="change-side">After:</span> {to}
                  </span>
                </dd>
              )}
            </div>
          )
        })}
      </dl>
      {'notes' in args && now.notes !== '' && now.notes !== args.notes && (
        <p className="hint">This replaces all your notes for this role. What &quot;After&quot; leaves out is gone.</p>
      )}
      {removed.map((field) => (
        <p key={field} className="hint">
          This removes the {CLEARED[field]} that you saved.
        </p>
      ))}
      {args.stage === 'applied' && !('applied_on' in args) && now.stage !== 'applied' && now.applied_on === null && <AppliedToday />}
      <Future on={args.applied_on} />
    </>
  )
}

/** The server refuses it, by Kenya's date; better known before Approve. */
function Future({ on }: { on: unknown }) {
  const [today] = useState(() => new Date(Date.now() + 3 * 3_600_000).toISOString().slice(0, 10))
  if (typeof on !== 'string' || on <= today) return null
  return <p role="alert">The date applied is in the future, so this change will be refused.</p>
}

function AppliedToday() {
  return <p className="hint">Also sets the date you applied to today.</p>
}
