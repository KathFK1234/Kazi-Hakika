import { Component, Suspense, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Loading } from './Loading'

/** A part of the site that loads by itself. If it breaks, the rest still works.
 * `heading`: h1 when it is the whole page. */
export class Part extends Component<{ name: string; heading?: 'h1' | 'h2'; children: ReactNode }, { broken: boolean }> {
  override state = { broken: false }

  static getDerivedStateFromError() {
    return { broken: true }
  }

  override render() {
    const { name, heading: Heading = 'h1', children } = this.props
    if (this.state.broken) {
      return (
        <section role="alert">
          <Heading>{name} didn&apos;t load</Heading>
          <p>
            The rest of the site works as usual: see the <Link to="/board">board</Link>, or{' '}
            <Link to="/check">check a job</Link>.
          </p>
          <button type="button" className="primary" onClick={() => window.location.reload()}>
            Try again
          </button>
        </section>
      )
    }
    return <Suspense fallback={<Loading />}>{children}</Suspense>
  }
}
