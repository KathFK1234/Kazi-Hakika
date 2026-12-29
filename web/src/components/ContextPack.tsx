import { useEffect, useId, useRef, useState } from 'react'
import { api } from '../api'
import { errorMessage } from '../errors'
import { ActionButton } from './ActionButton'

type State = { kind: 'idle' | 'busy' | 'copied' } | { kind: 'shown'; text: string } | { kind: 'error'; message: string }

/** Copies the Markdown context pack. Nothing is sent anywhere: it goes to the
 *  clipboard, or to a box to copy from where the browser won't allow that. */
export function ContextPackButton({ applicationId, label }: { applicationId?: string; label: string }) {
  const [state, setState] = useState<State>({ kind: 'idle' })
  const box = useRef<HTMLTextAreaElement>(null)
  const id = useId()

  // Once the box is there: ready to copy, and read out.
  useEffect(() => {
    if (state.kind !== 'shown') return
    box.current?.focus()
    box.current?.select()
  }, [state])

  async function copy() {
    setState({ kind: 'busy' })
    const pack = api.contextPack(applicationId)
    try {
      // Safari only allows this inside the tap, so the text goes in as a promise.
      if (typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
        const item = new ClipboardItem({
          'text/plain': pack.then((text) => new Blob([text], { type: 'text/plain' })),
        })
        await navigator.clipboard.write([item])
      } else {
        await navigator.clipboard.writeText(await pack)
      }
      setState({ kind: 'copied' })
    } catch {
      // Either the pack couldn't be made, or only the copying was refused.
      pack.then(
        (text) => setState({ kind: 'shown', text }),
        (e: unknown) => setState({ kind: 'error', message: errorMessage(e) }),
      )
    }
  }

  return (
    <div className="context-pack">
      <ActionButton type="button" busy={state.kind === 'busy'} onClick={() => void copy()}>
        {state.kind === 'busy' ? 'Copying…' : label}
      </ActionButton>
      <p role="status" className="context-pack-status">
        {state.kind === 'copied' &&
          (applicationId
            ? 'Copied. Paste it into your chatbot. It includes your notes on this role, so check it first.'
            : 'Copied. Paste it into your chatbot. It lists your roles, stages and deadlines, so check it first.')}
        {state.kind === 'shown' && "Your browser didn't allow copying. Copy the text below."}
      </p>
      {state.kind === 'error' && (
        <p className="form-error" role="alert">
          {state.message}
        </p>
      )}
      {state.kind === 'shown' && (
        <div className="field">
          <label htmlFor={id}>Context pack</label>
          <textarea id={id} ref={box} rows={10} readOnly value={state.text} />
        </div>
      )}
    </div>
  )
}
