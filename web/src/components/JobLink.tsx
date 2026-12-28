/** A link to the job ad, only for http(s) URLs (the API refuses others too). */
export function JobLink({ url, label = 'Open job ad', short = false }: { url: string | null; label?: string; short?: boolean }) {
  if (!url || !/^https?:\/\//i.test(url)) return null
  return (
    <a className="job-link" href={url} target="_blank" rel="noopener noreferrer">
      {/* Short: "Ad" to the eye, the whole name to a screen reader. */}
      <span className={short ? 'visually-hidden' : undefined}>{label}</span>{' '}
      <span aria-hidden="true">{short && 'Ad '}↗</span>
      <span className="visually-hidden"> (opens in a new tab)</span>
    </a>
  )
}
