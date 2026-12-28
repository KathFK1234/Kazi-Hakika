import { useRef, type ReactNode } from 'react'
import { Link } from 'react-router'
import { STAGE_LABELS, type Stage } from '../api'
import { Hills } from '../components/Hills'
import { StageMark } from '../components/StageMark'
import { useFeatures, useMetaState } from '../features'
import { useArrivals } from '../motion'
import { useTitle } from '../useTitle'

// What signed-out visitors see at /. One idea per screen; the rest is folded
// under "Good to know". Only claim what works today: anything planned sits
// under "What is coming next?". The pictures are made-up examples.

const EXAMPLE: { stage: Stage; role: string; company: string; due: string }[] = [
  { stage: 'saved', role: 'Frontend engineer', company: 'Fintech startup', due: 'Due in 5 days' },
  { stage: 'applied', role: 'Data analyst', company: 'Bank', due: 'Due tomorrow' },
  { stage: 'interview', role: 'QA engineer', company: 'Logistics firm', due: 'Due in 9 days' },
]

export function LandingPage() {
  const { dira, connector } = useFeatures()
  const known = useMetaState().state === 'ready'
  useTitle('Job application tracker')
  const page = useRef<HTMLDivElement>(null)
  useArrivals(page, '.idea > *, .yours, .more-to-know')
  return (
    <div className="landing" ref={page}>
      <section className="hero" aria-labelledby="hero-title">
        <Hills />
        <div className="hero-text">
          <h1 id="hero-title">
            Track every role. <span className="hero-second">Spot the fakes.</span>
          </h1>
          <p className="lead">A free job tracker for tech job seekers in Kenya, with a check for fake job ads.</p>
          <div className="cta">
            <Link className="button primary" to="/signup">
              Create a free account
            </Link>
            <Link className="button quiet" to="/check">
              Check a job ad
            </Link>
          </div>
        </div>
        <p className="hero-promise">
          No CV. No phone number. We never apply for you. <Link to="/privacy">How we handle your data</Link>
        </p>
      </section>

      <section className="idea" aria-labelledby="track-title">
        <div className="idea-text">
          <h2 id="track-title">See where you stand</h2>
          <p>
            Every role in its stage, with your own notes. If you like, a morning email when a deadline is 3 days away or
            less.
          </p>
        </div>
        <div className="picture" aria-hidden="true">
          {EXAMPLE.map((card) => (
            <div className="picture-card" key={card.stage}>
              <p className="picture-stage">
                <StageMark stage={card.stage} /> {STAGE_LABELS[card.stage]}
              </p>
              <p className="picture-role">{card.role}</p>
              <p className="muted">{card.company}</p>
              <p className="muted">{card.due}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="idea turned" aria-labelledby="check-title">
        <div className="idea-text">
          <h2 id="check-title">Is this job real?</h2>
          <p>Paste an ad and get plain warnings. No account needed, and we don&apos;t keep what you paste.</p>
          <Link className="button" to="/check">
            Try it on an ad
          </Link>
        </div>
        <div className="picture" aria-hidden="true">
          <div className="picture-ad">
            <p className="muted">An example ad</p>
            <p className="picture-role">“Pay KES 500 by M-Pesa to book your interview”</p>
          </div>
          <div className="picture-verdict">
            <span className="picture-sign">✕</span>
            <div>
              <p className="picture-role">Likely a scam</p>
              <p className="muted">It asks for money. Never pay to apply.</p>
            </div>
          </div>
        </div>
      </section>

      <section className="yours" aria-labelledby="yours-title">
        <h2 id="yours-title">Only you see it</h2>
        <p>Your applications are yours. Download them or delete them whenever you like.</p>
        <Link className="button primary" to="/signup">
          Create a free account
        </Link>
      </section>

      <section className="more-to-know" aria-labelledby="know-title">
        <h2 id="know-title">Good to know</h2>
        <Answer question="What does it cost?">
          <p>Nothing. It is free to use, without ads, and run on a small budget with hard limits on cost.</p>
        </Answer>
        <Answer question="Will you apply for me?">
          <p>
            No. We never apply for jobs or contact employers on your behalf, and we never promise you a job. We help you
            stay organised and spot fake ads.
          </p>
        </Answer>
        <Answer question="What do you keep about me?">
          <p>
            Your tracker only: no CVs, phone numbers, ID numbers or tracking scripts.{' '}
            <Link to="/privacy">How we handle your data</Link>
          </p>
        </Answer>
        <Answer question="Where do the roles on the board come from?">
          <p>
            Other job seekers share them, and every post goes through the same checks. <Link to="/board">See the board</Link>
          </p>
        </Answer>
        <Answer question="Can I use my own AI?">
          <p>
            Yes.{' '}
            {known && connector
              ? 'Connect Claude or ChatGPT, or copy a context pack into any chatbot.'
              : 'Copy a context pack of your applications into any chatbot.'}{' '}
            <Link to="/connect">How it works</Link>
          </p>
        </Answer>
        {known && !(connector && dira) && (
          <Answer question="What is coming next?">
            <p className="muted">Being built now; not available yet.</p>
            <ul>
              {!connector && (
                <li>
                  <strong>Your own AI assistant, connected.</strong> Let Claude or ChatGPT read your tracker and help you
                  prepare. It coaches; it never applies for you.
                </li>
              )}
              {!dira && (
                <li>
                  <strong>Dira, your career compass.</strong> Optional check-ins on where you want your career to go, and
                  how that changes over time.
                </li>
              )}
            </ul>
          </Answer>
        )}
        <Answer question="What does the name mean?">
          <p>
            <span lang="sw">Kazi hakika</span> means “verified work” in Kiswahili.
          </p>
        </Answer>
      </section>
    </div>
  )
}

function Answer({ question, children }: { question: string; children: ReactNode }) {
  return (
    <details className="answer">
      <summary>{question}</summary>
      {children}
    </details>
  )
}
