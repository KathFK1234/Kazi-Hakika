import { SITE_KEY } from './siteKey'

/** What /privacy says about the chat while it is on. `free`: the site has its
 * TensorPass key, so free answers and TensorPass's own sign-in exist. */
export default function ChatPrivacy({ free = Boolean(SITE_KEY) }: { free?: boolean }) {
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
          pages yourself. We don&apos;t keep them. We never see your conversation, your AI account or its key, and the
          chat can&apos;t read your Kazi Hakika account.
        </li>
        <li>
          The conversation stays in your browser, in that tab, until you press New chat, sign out in the chat or close
          the tab. Your browser may bring it back if you reopen the tab, so press New chat first on a shared computer. If you sign in
          to an AI account on the page itself, its key stays in your browser until you sign out in the chat, even after
          you close the tab: on a shared computer, sign out there.
          {free && ' Your browser also remembers how many free answers are left.'} If you use the TensorPass app on Android,
          a random code that lets the app recognise this site stays in your browser too.
        </li>
      </ul>
    </>
  )
}
