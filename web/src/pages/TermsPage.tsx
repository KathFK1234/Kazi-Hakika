import { Link } from 'react-router'
import { useTitle } from '../useTitle'

// A draft until Katheu has approved it: shown only with TERMS_PUBLISHED.
export function TermsPage() {
  useTitle('Terms')
  return (
    <article className="prose">
      <h1>Terms, in plain words</h1>
      <p>
        These are the rules for using Kazi Hakika, which is run by Katheu Kilonzo from Kenya. By creating an account you
        agree to them. How your data is handled is in <Link to="/privacy">Your data</Link>.
      </p>

      <h2>What it is</h2>
      <ul>
        <li>A free tracker for your job applications, a shared board of roles, and a checker for suspicious job ads.</li>
        <li>It isn&apos;t an employer, a recruiter or an employment agency. It never applies for you and never promises a job.</li>
        <li>
          The checks follow fixed rules and can be wrong both ways. &ldquo;Verified&rdquo; means the automatic
          checks passed, or a moderator checked it and said why. It isn&apos;t a guarantee that a job is real, and a warning isn&apos;t proof that one is fake.
        </li>
        <li>Dira is for reflection. It isn&apos;t career, medical or legal advice.</li>
      </ul>

      <h2>Your account</h2>
      <ul>
        <li>You need to be 18 or older, and to use an email address that is yours.</li>
        <li>Keep your password to yourself. Tell us if you think someone else has used your account.</li>
        <li>You can download your data and delete your account at any time, in Settings.</li>
      </ul>

      <h2>What you post</h2>
      <ul>
        <li>What you write stays yours. What you share on the board is public, and you let us show it there.</li>
        <li>Share only roles you believe are real. Don&apos;t post fees, personal details of others, or anything unlawful.</li>
        <li>Don&apos;t file false reports, get around the limits, or try to reach other people&apos;s data.</li>
        <li>
          Moderators may hide or remove posts, and we may close accounts that break these rules. If you think we got it
          wrong, write to us.
        </li>
      </ul>

      <h2>AI apps you connect</h2>
      <ul>
        <li>
          Connecting an AI app is your choice, and you choose what it may do. What it reads is then handled by that
          company under its own terms.
        </li>
        <li>You are responsible for what you let it do here, including anything it posts for you.</li>
      </ul>

      <h2>How long things are kept</h2>
      <ul>
        <li>Your account and applications stay until you delete them. Deleting is immediate and can&apos;t be undone. If a role you shared was ever up on the board, nobody can choose your handle for 12 months after that.</li>
        <li>
          Board roles leave the board after their deadline (or 60 days after posting if they have none) and are deleted
          180 days after that.
        </li>
      </ul>

      <h2>The service itself</h2>
      <ul>
        <li>It is free and run by one person. It may be slow, change, stop for a while, or end. If it ends, we will say so by email first, so you can download your data.</li>
        <li>
          Nothing here limits any right you have under Kenyan law that can&apos;t be limited. Beyond that, we aren&apos;t
          responsible for what an employer, an advertiser or an app you connect does.
        </li>
        <li>Kenyan law applies.</li>
        <li>If these terms change in a way that matters, we will say so here and by email before it takes effect.</li>
      </ul>
      <p>
        Questions or complaints: <a href="mailto:fkatheukilonzo@gmail.com">fkatheukilonzo@gmail.com</a>.
      </p>
    </article>
  )
}
