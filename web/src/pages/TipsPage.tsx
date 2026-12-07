import { useLinks } from '../features'
import { useTitle } from '../useTitle'

/** Links only: no payment happens here (SPEC 4.5). */
export function TipsPage() {
  useTitle('Buy us a coffee')
  const { tip_kenya, tip_international } = useLinks()
  return (
    <article className="prose">
      <h1>Buy us a coffee</h1>
      <p>
        Kazi Hakika is free, with no ads, and stays free whether you give or not. If it helped you, and you can spare it,
        a tip helps pay for the server.
      </p>
      <p>
        Please don&apos;t give if money is tight while you look for work. Nothing here works better for people who tip,
        and nobody here can see who did.
      </p>
      <ul className="tips">
        {tip_kenya && (
          <li>
            <a className="button" href={tip_kenya} rel="noopener noreferrer">
              Tip with M-Pesa
            </a>
          </li>
        )}
        {tip_international && (
          <li>
            <a className="button" href={tip_international} rel="noopener noreferrer">
              Tip from outside Kenya
            </a>
          </li>
        )}
      </ul>
      <p className="hint">
        These open another site, which takes the payment under its own terms and fees. We never ask for money anywhere
        else, and no employer on the board may ask you for any.
      </p>
    </article>
  )
}
