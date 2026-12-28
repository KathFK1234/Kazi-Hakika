import { useRef, useState } from 'react'

/** One line to paste elsewhere, with a button that copies it. Where the
 *  browser won't allow that, the line is selected instead. */
export function CopyLine({ text, what }: { text: string; what: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'selected'>('idle')
  const line = useRef<HTMLElement>(null)

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setState('copied')
    } catch {
      if (line.current) getSelection()?.selectAllChildren(line.current)
      setState('selected')
    }
  }

  return (
    <div className="copy-line">
      <code ref={line}>{text}</code>
      <button type="button" aria-label={`Copy ${what}`} onClick={() => void copy()}>
        Copy
      </button>
      <span role="status">
        {state === 'copied' && 'Copied.'}
        {state === 'selected' && "Your browser didn't allow copying. It is selected: copy it yourself."}
      </span>
    </div>
  )
}
