import { SITE_KEY } from './siteKey'

/** What /privacy says about the chat while it is on. `free`: the site has its
 * TensorPass key, so free answers and TensorPass's own sign-in exist.
 * `tracker`: the second chat, on the person's own applications, is on too. */
export default function ChatPrivacy({ free = Boolean(SITE_KEY), tracker = false }: { free?: boolean; tracker?: boolean }) {
  return (
    <>
      <h2>Ask Kazi Hakika (the chat)</h2>
      <ul>
        <li>
          Only if you use it. The answers come from an AI account you connect yourself: the AI Wallet extension, the
          TensorPass app, {free && 'TensorPass, '}or OpenRouter. Your questions, our instructions to the AI and what our
          board and checks return go from your browser straight to that service and the AI company it uses. They handle
          them under their own terms, may keep them, and may be outside Kenya.
        </li>
        {free && (
          <>
            <li>
              Before you connect an account you get a few free answers a day. They go through TensorPass to outside AI
              models, whose providers may learn from (train on) your question. Don&apos;t paste personal details.
            </li>
            <li>
              To count free answers, your browser sends TensorPass a fingerprint of your device: a scrambled code made
              from things like its screen, graphics and fonts, and the same in a private window. Opening the chat, and connecting an account in it, also
              tells TensorPass that this happened on this site. Like any service you reach, TensorPass sees your IP
              address.
            </li>
          </>
        )}
        <li>
          Our server gets only the searches and job ads the AI sends to our board and checks, as if you had used those
          pages yourself. We don&apos;t keep them. We never see your conversation, your AI account or its key, and{' '}
          {tracker ? 'this' : 'the'} chat can&apos;t read your Kazi Hakika account.
        </li>
        <li>
          The conversation stays in your browser, in that tab, until you press New chat, sign out in the chat{tracker && ' or of Kazi Hakika,'} or close
          the tab. Your browser may bring it back if you reopen the tab, so press New chat first on a shared computer. If you sign in
          to an AI account on the page itself, its key stays in your browser until you sign out in the chat{tracker && ' or of Kazi Hakika'}, even after
          you close the tab: on a shared computer, sign out {tracker ? 'when you are done' : 'there'}.
          {free && ' Your browser also remembers how many free answers are left.'} If you use the TensorPass app on Android,
          a random code that lets the app recognise this site stays in your browser too.
        </li>
      </ul>
      {tracker && (
        <>
          <h2>Ask about my applications (the chat on your tracker)</h2>
          <ul>
            <li>
              Only if you open it while signed in. What the AI looks up in your tracker goes from our server to your
              browser, and from there to the AI account you connected: roles, companies, links, stages and their dates,
              deadlines, salary notes, and your private notes. That service and the AI company it uses handle it under
              their own terms, may keep it, and may be outside Kenya.
            </li>
            <li>It never uses the free answers, because the models behind those may learn from what they are sent.</li>
            <li>
              It can add a role to your tracker or change one, but not delete any. You see each change first, with what
              is there now and what would replace it, and it happens only if you approve it.
            </li>
            <li>
              So that no change is made twice, we keep a scrambled code of each one you approve, and which role it was
              for, for up to two days. We don&apos;t keep what you asked or what the AI looked up.
            </li>
            <li>
              Signing out of Kazi Hakika also ends the chats: your browser forgets what was said in them, and the AI
              account you connected is signed out or disconnected here. If your sign-in runs out by itself while the
              site is closed, a connected AI account stays until you sign out in the chat.
            </li>
          </ul>
        </>
      )}
    </>
  )
}
