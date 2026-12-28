/** The sun coming up behind a hill, while something is on its way. It shows
 *  only after a moment, so what comes at once doesn't flicker; the words are
 *  for screen readers, and for people who ask for less motion. */
export function Loading({ children = 'Loading…' }: { children?: string }) {
  return (
    <p className="loading" aria-busy="true">
      <Sunrise />
      <span className="loading-words">{children}</span>
    </p>
  )
}

export function Sunrise() {
  return (
    <svg className="sunrise" viewBox="0 0 64 40" aria-hidden="true" focusable="false">
      <circle cx="32" cy="19" r="12" className="sunrise-sun" />
      <path d="M0 40Q14 27 27 30Q48 35 64 40z" className="sunrise-hill" />
    </svg>
  )
}

/** Quiet shapes where cards are about to be. */
export function Waiting({ shape, count }: { shape: 'roles' | 'stages' | 'counts'; count: number }) {
  return (
    <div className={`waiting waiting-${shape}`} aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <span key={i} />
      ))}
    </div>
  )
}
