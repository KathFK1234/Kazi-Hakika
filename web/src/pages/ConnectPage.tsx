import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { useAuth } from '../auth-context'
import { ContextPackButton } from '../components/ContextPack'
import { WhenKnown } from '../components/WhenKnown'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'

// When the two companies' own pages were last read for this page.
const CHECKED = '30 November 2026'

function Out({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} rel="noreferrer">
      {children}
    </a>
  )
}

export function ConnectPage() {
  useTitle('Use your own AI')
  const { me } = useAuth()
  const { connector, dira } = useFeatures()
  return (
    <article className="prose">
      <h1>Use your own AI</h1>
      <p>
        The AI assistant you already use can coach you through your job search, using what it knows about you and what
        you track here. Kazi Hakika runs no AI of its own, and no AI here ever applies for you or emails an employer.
      </p>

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
        The rules mention check_job. Without the connector, run the check yourself at <Link to="/check">Check a job</Link>{' '}
        and paste the result.
      </p>

      <h2>Connect it directly</h2>
      <WhenKnown>{connector ? <Guides dira={dira} /> : <NotYet />}</WhenKnown>
    </article>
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
      <p>The server address, exactly as it must be entered:</p>
      <p className="server-address">
        <code>{server}</code>
      </p>

      <h3>Claude</h3>
      <ol>
        <li>In Claude on the web or the desktop app, open Customize, then Connectors.</li>
        <li>Choose + Add, then Add custom connector.</li>
        <li>Name it Kazi Hakika, paste the server address and continue.</li>
        <li>Keep &ldquo;Sign in now&rdquo;. For the OAuth client, choose &ldquo;Register automatically&rdquo;. Then add it.</li>
        <li>Sign in here when asked, check that the address shown is claude.ai, and choose what to allow.</li>
        <li>In a chat, turn it on from the + menu, under Connectors.</li>
      </ol>
      <p className="hint">
        Plans: Claude&apos;s help pages list custom connectors on every plan. Free allows one. On Team and Enterprise,
        an owner adds it first, under Organization settings, and then each person connects. Source:{' '}
        <Out href="https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp">
          Claude Help Center
        </Out>
        , checked {CHECKED}.
      </p>

      <h3>ChatGPT</h3>
      <ol>
        <li>
          In ChatGPT on the web, open <Out href="https://chatgpt.com/plugins">Plugins</Out>.
        </li>
        <li>Choose the plus button, then Add custom MCP server.</li>
        <li>Name it Kazi Hakika and paste the server address under Connection.</li>
        <li>Choose OAuth, with dynamic client registration (DCR) if it asks, accept the risk notice and choose Create as a plugin.</li>
        <li>Install it, sign in here when asked, check that the address shown is chatgpt.com, and choose what to allow.</li>
        <li>In a chat, type @ and pick Kazi Hakika. ChatGPT asks you before it changes anything.</li>
      </ol>
      <p className="hint">
        Plans: OpenAI&apos;s help page says full support, changes included, is for Business, Enterprise and Edu
        workspaces on the web (on Business, only admins and owners can add it). It says Pro can connect with read access
        only, and doesn&apos;t list Plus, Go or Free. If you don&apos;t see the option, use the context pack. Sources:{' '}
        <Out href="https://help.openai.com/en/articles/12584461-developer-mode-and-full-mcp-connectors-in-chatgpt-beta">
          OpenAI Help Center
        </Out>{' '}
        and{' '}
        <Out href="https://developers.openai.com/api/docs/guides/developer-mode">OpenAI&apos;s guide</Out>, checked{' '}
        {CHECKED}. These menus change often.
      </p>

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
