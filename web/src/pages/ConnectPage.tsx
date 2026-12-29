import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { useAuth } from '../auth-context'
import { ContextPackButton } from '../components/ContextPack'
import { CopyLine } from '../components/CopyLine'
import { WhenKnown } from '../components/WhenKnown'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'

// When the two companies' own pages were last read for this page.
const CHECKED = '28 December 2026'

function Out({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} rel="noreferrer">
      {children}
    </a>
  )
}

export function ConnectPage() {
  useTitle('Use your own AI')
  const { connector, assistant, dira } = useFeatures()
  return (
    <article className="prose connect">
      <h1>Use your own AI</h1>
      <p>
        The AI assistant you already use can coach you through your job search, using what it knows about you and what
        you track here. Kazi Hakika runs no AI of its own, and no AI here ever applies for you or emails an employer.
      </p>
      {/* Once it is on, the direct way comes first; until then, what works today does. */}
      {connector ? (
        <>
          {assistant && <TwoWays />}
          <h2>Connect your AI app</h2>
          <Guides dira={dira} />
          <ByHand />
        </>
      ) : (
        <>
          <ByHand />
          <h2>Connect it directly</h2>
          <WhenKnown>
            <NotYet />
          </WhenKnown>
        </>
      )}
    </article>
  )
}

function TwoWays() {
  return (
    <dl className="two-ways">
      <div>
        <dt className="lone">
          <Link to="/ask">Ask</Link>
        </dt>
        <dd>Brings your AI into this site, to look through the board and check a job. It doesn&apos;t see your tracker.</dd>
      </div>
      <div>
        <dt>Connect</dt>
        <dd>Lets your own AI app, such as Claude or ChatGPT, work with your tracker. You choose what it may do.</dd>
      </div>
    </dl>
  )
}

/** What works with any chatbot, whatever is switched on. */
function ByHand() {
  const { me } = useAuth()
  return (
    <>
      <h2>With any chatbot, free plans too</h2>
      <ol>
        <li>Copy your context pack: the coaching rules, a summary of your applications and, from a role&apos;s page, that role.</li>
        <li>Check it. It includes your notes when copied from a role&apos;s page. Take out anything you don&apos;t want to share.</li>
        <li>Paste it as the first message of a new chat, then ask your question.</li>
      </ol>
      {me ? (
        <ContextPackButton label="Copy context pack" />
      ) : (
        <p>
          <Link to="/login">Sign in</Link> to copy yours.
        </p>
      )}
      <p className="hint">
        Nothing is sent anywhere until you paste it. After that, it is handled under that AI company&apos;s terms.
      </p>

      <h2>Keep the coaching rules in your assistant</h2>
      <p>The same rules as a file, so you don&apos;t have to paste them each time.</p>
      <p>
        <a className="button" href="/api/rules" download="kazi-hakika-rules.md">
          Download the rules (.md)
        </a>
      </p>
      <ul>
        <li>
          <strong>Claude:</strong> make a Project, open its instructions and paste the rules in.
        </li>
        <li>
          <strong>ChatGPT:</strong> paste them into a Project&apos;s instructions, or into custom instructions if they fit.
        </li>
      </ul>
      <p className="hint">
        The rules mention check_job. If your assistant isn&apos;t connected, run the check yourself at <Link to="/check">Check a job</Link>{' '}
        and paste the result.
      </p>
    </>
  )
}

function NotYet() {
  return (
    <p className="notice">
      The connector, which lets Claude or ChatGPT read and update your tracker with your permission, is built but not
      switched on. You can&apos;t connect an app yet. The two ways above work today.
    </p>
  )
}

function Guides({ dira }: { dira: boolean }) {
  const server = `${window.location.origin}/mcp`
  return (
    <>
      <p>
        The connector lets your assistant read your tracker, look up deadlines, search the board and check a job. It can
        also add and update roles, or share a role on the board, but only if you tick those boxes when you connect: they
        start unticked.{dira && ' Reading your Dira check-ins and entries, and adding entries, are separate boxes that start unticked too.'}{' '}
        You can <Link to="/connected-apps">disconnect it</Link> at any time.
      </p>
      <p>Every app asks for this address:</p>
      <CopyLine text={server} what="the server address" />

      <section className="panel">
        <h3>Claude</h3>
        <ol>
          <li>
            On the web or in the desktop app, open{' '}
            <Out href="https://claude.ai/customize/connectors">Customize, then Connectors</Out>.
          </li>
          <li>Choose + Add, then Add custom connector. Paste the address and continue.</li>
          <li>
            Keep OAuth as the sign-in method. For the OAuth client, choose <strong>Automatic registration (DCR)</strong>.
            Then add it.
          </li>
          <li>Choose Connect and sign in here. Check that the address shown is claude.ai, and tick what you allow.</li>
          <li>In a chat, open the + menu, then Connectors, and turn Kazi Hakika on.</li>
        </ol>
        <p className="hint">
          Every plan, says Claude&apos;s help page; Free allows one custom connector. On Team and Enterprise an owner adds
          it first, then each person connects. Source:{' '}
          <Out href="https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp">
            Claude Help Center
          </Out>
          , checked {CHECKED}.
        </p>
      </section>

      <section className="panel">
        <h3>Claude Code</h3>
        <ol>
          <li>
            In a terminal, add it:
            <CopyLine text={`claude mcp add --transport http kazi-hakika ${server}`} what="the command that adds it" />
          </li>
          <li>
            Sign in:
            <CopyLine text="claude mcp login kazi-hakika" what="the command that signs in" />
          </li>
          <li>Your browser opens this site. The address shown is localhost, your own computer. Tick what you allow.</li>
        </ol>
        <p className="hint">
          Source: <Out href="https://code.claude.com/docs/en/mcp">Claude Code&apos;s guide</Out>, checked {CHECKED}.
        </p>
      </section>

      <section className="panel">
        <h3>ChatGPT</h3>
        <ol>
          <li>
            On the web, open <Out href="https://chatgpt.com/plugins">Plugins</Out>.
          </li>
          <li>Choose the plus button, then Add custom MCP server.</li>
          <li>Name it Kazi Hakika and paste the address under Connection. For authentication, choose OAuth.</li>
          <li>Read the risk notice, tick that you want to continue, and choose Create as a plugin.</li>
          <li>Install it and sign in here. Check that the address shown is chatgpt.com, and tick what you allow.</li>
          <li>In a new chat, type @ and pick Kazi Hakika. By default, ChatGPT asks you before it changes anything.</li>
        </ol>
        <p className="hint">
          OpenAI&apos;s help page lists this for Business, Enterprise and Edu workspaces, on the web only, and an admin may
          have to add it. It doesn&apos;t mention Free, Go, Plus or Pro. If you don&apos;t see the option, use the context
          pack below. Sources:{' '}
          <Out href="https://help.openai.com/en/articles/12584461-developer-mode-and-full-mcp-connectors-in-chatgpt-beta">
            OpenAI Help Center
          </Out>{' '}
          and <Out href="https://developers.openai.com/api/docs/guides/developer-mode">OpenAI&apos;s guide</Out>, checked{' '}
          {CHECKED}. These menus change often.
        </p>
      </section>

      <h3>Good to know</h3>
      <ul>
        <li>
          If it says it doesn&apos;t have permission for something you want, connect it again and tick that box. The new
          connection replaces the old one, so tick everything you want it to keep.
        </li>
        <li>Your assistant should ask before it adds or changes anything. Read what it proposes.</li>
        <li>It can&apos;t delete roles, see your email address or password, apply for a job or email anyone.</li>
        <li>What it reads is then handled under that AI company&apos;s terms, outside Kazi Hakika.</li>
        <li>
          Text in a job ad could try to mislead your assistant. The rules and the server tell it not to follow such text,
          but stay alert.
        </li>
        <li>
          Don&apos;t connect an app you don&apos;t know. Access ends when you disconnect it, reset your password, or after
          30 days without use.
        </li>
        <li>The first message after a quiet time can take a few seconds, while our server wakes up.</li>
      </ul>
    </>
  )
}
