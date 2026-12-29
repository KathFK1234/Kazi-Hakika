import { lazy } from 'react'
import { Link } from 'react-router'
import { Part } from '../components/Part'
import { WhenKnown } from '../components/WhenKnown'
import { useFeatures } from '../features'
import { useTitle } from '../useTitle'

const ChatPrivacy = lazy(() => import('../ask/ChatPrivacy'))

export function PrivacyPage() {
  useTitle('Your data')
  const { dira, connector, assistant, assistant_tracker, terms, invite_only, counts, email } = useFeatures()
  // True whatever is switched on, so it is there even if the rest can't be.
  const responsible = (
    <>
      <h2>Who is responsible</h2>
      <p>
        Kazi Hakika is run by Katheu Kilonzo, who decides how your data is used and is responsible for it (the data
        controller). For any question or request about your data, or to complain, write to{' '}
        <a href="mailto:fkatheukilonzo@gmail.com">fkatheukilonzo@gmail.com</a>. You can also complain to Kenya&apos;s
        Office of the Data Protection Commissioner.
      </p>
    </>
  )
  return (
    <article className="prose">
      <h1>Your data, in plain words</h1>
      <WhenKnown ifFailed={responsible}>
        {!terms && (
          <p className="muted">
            This is a short notice while the service is being built. A full privacy policy and terms come before launch.
          </p>
        )}

        {responsible}

        <h2>What we store</h2>
        <ul>
          <li>Your email address, a password hash (never the password itself) and the public handle you choose.</li>
          <li>The roles you track: title, company, link, stage, dates, salary note, tags and your notes, plus when each stage changed.</li>
          <li>Whether your email is confirmed, whether you want reminder emails and whether a role you shared was ever up on the board.</li>
          <li>When you signed up and when each current sign-in started, and the last day we sent you a reminder email.</li>
          <li>
            Roles you share on the board: title, company, link, location, deadline and the results of the automatic checks.
            These are public, shown with your handle (never your name or email). The ad text and agency name you paste to
            run the checks are used once and not saved.
          </li>
          <li>
            Reports you file about board roles, or about the company behind one: the reason, your note and, for a company,
            its name, seen only by you and the moderators. Reports about a company are deleted when a moderator has dealt
            with them, or 180 days after you send them.
          </li>
          <li>
            If you are a moderator and edit or confirm a role on the board: that it was you, and when, seen only by
            moderators. The reason you give for confirming a role is public, without your name.
          </li>
          <li>
            In your browser: one cookie that keeps you signed in (removed when you sign out or after 14 days) and, only if
            you pick them, your light or dark theme, whether your tracker shows as a board or a list and whether the side
            menu is folded. {assistant
              ? 'We use nothing to track you. The chat keeps more there, if you use it (see below).'
              : 'Nothing is used for tracking.'}
          </li>
        </ul>

        <h2>What we count</h2>
        {counts ? (
          <p>
            One number a day for each of these: accounts created, roles tracked, roles shared, jobs checked
            {connector && ', and uses of each thing a connected app can do'}. The numbers hold nothing about anyone: no
            account, address, device or time of day. Nothing in Dira is counted. They go after 400 days.
          </p>
        ) : (
          <p>We don&apos;t keep any counts of how the site is used.</p>
        )}
        {invite_only && (
          <p>
            New accounts need an invite code. We keep each code only scrambled (hashed), with how many people it has let
            in and until when it works, and never which account used it.
          </p>
        )}

        <h2>What we don't store</h2>
        <ul>
          <li>No CVs, phone numbers, dates of birth or ID numbers. Please don't paste them into notes.</li>
          <li>No tracking or advertising scripts. The app holds your IP address only in memory, for a short time, to stop password guessing and overuse, and never saves it (our host&apos;s own request logs are described below).</li>
          <li>No AI model runs on our side.</li>
          <li>
            Nothing you paste into the page <Link to="/check">Is this job real?</Link> We only keep, for 7 days (a daily clean-up removes it), when each
            website&apos;s domain was registered, so the same link gets the same answer quickly.
          </li>
        </ul>

        <h2>Who else handles it</h2>
        <ul>
          <li>
            Railway hosts the app and its database on servers in Amsterdam, the Netherlands (EU). Like most hosts, it logs
            each request to the app: your IP address, your browser type, the time and the address asked for (for a board
            search, that includes the words you searched for), and keeps those logs for a limited time under its own policy.
          </li>
          <li>
            {email === 'brevo' ? 'Brevo, a service based in France (EU),' : 'Resend, a service based in the United States,'}{' '}
            sends our emails (confirmation, password reset and the daily reminder), so it sees your email address and the
            email&apos;s content, and keeps its own delivery logs.
            {email === 'brevo' &&
              ' Brevo also keeps copies of the emails. It counts how often they are opened and their links are pressed; we have set it not to link those counts to you.'}
          </li>
          <li>So your data is stored and processed outside Kenya, by these two providers only (and{assistant && ', if you use them, the chat’s AI services and'} any AI app you choose to use with it).</li>
          <li>
            To check a job link, our server visits it and asks rdap.org and the domain&apos;s registry when the
            domain was registered. While a role is on the board, the server visits its link again about once a day to
            see that it still opens. Those sites see a request from our server, never your details.
          </li>
        </ul>

        {dira && (
          <>
            <h2>Career check-ins (Dira)</h2>
            <ul>
              <li>
                Only if you use them: your check-in answers (the role you&apos;re aiming for, what excited, energised or
                drained you, what you&apos;d keep or change, and optional confidence ratings), your wins, learnings and
                goals, the tags on your roles, and your career map: what you put on it, the copies kept at check-ins (24 at
                most, the oldest goes first) and what a connected app suggested for it (deleting the map deletes that too).
              </li>
              <li>
                This is the most private data we hold. Only you can see it{connector && ', and an AI app only if you tick that when you connect it'}: it is never shown on the board, never counted
                in any statistics and never written to our logs.
              </li>
              <li>
                Check-in reminders are off unless you turn them on, and the email holds only a link, never anything you
                wrote. Patterns are simple counts from your own tracker, worked out when you open the page.
              </li>
              <li>It is in your data download, and deleting a check-in, an entry, your map, a copy of it or your account removes it for good.</li>
            </ul>
          </>
        )}

        {assistant && (
          <Part name="The part about the chat" heading="h2">
            <ChatPrivacy tracker={assistant_tracker} />
          </Part>
        )}

        <h2>Using your own AI</h2>
        <ul>
          <li>
            A context pack is made when you press copy and goes only to your own clipboard. We don&apos;t keep it or send
            it anywhere. Once you paste it into a chatbot, that company handles it under its own terms.
          </li>
          {connector ? (
            <>
              <li>
                If you connect an AI app, we store the name and return address it registered with, what you allowed, when
                you connected it and roughly when it was last used, and scrambled (hashed) copies of its access keys.
              </li>
              <li>
                Through the connection it can do only what you ticked. Reading your applications, with their notes and
                salary notes, starts ticked; adding or changing them, and sharing roles on the board, start unticked.{' '}
                {dira
                  ? 'Reading your Dira check-ins and entries, and adding entries, start unticked too. Adding entries lets it suggest items for your map too, which you accept or dismiss; it cannot read your map. Ticking the first shares your latest check-in in full, the roles you were aiming for in earlier ones, your entries, and counts and tags worked out from your applications. '
                  : ''}
                It never gets your email address or your password. If it shares a role on the board for you, it sees your handle, as everyone does. What it reads leaves Kazi
                Hakika and is handled by that company (for example Anthropic or OpenAI, in the United States) under its own
                terms, and may be kept in your chats there.
              </li>
              <li>We don&apos;t record what it asked for or what it was sent.</li>
              <li>
                Access keys last an hour and renew for as long as the app uses them, up to 30 days between uses. You can{' '}
                <Link to="/connected-apps">disconnect an app</Link> at any time; its access ends straight away. Resetting
                your password disconnects every app.
              </li>
            </>
          ) : (
            <li>Connecting an AI app to your account isn&apos;t switched on, so no app can read your tracker.</li>
          )}
        </ul>

        <h2>How long we keep it</h2>
        <ul>
          <li>Your account and applications stay until you delete them.</li>
          <li>An account whose email is never confirmed and which is never used (nothing tracked, written, shared or connected) is deleted 30 days after sign-up.</li>
          <li>
            Board roles leave the board after their deadline (or 60 days after posting if they have none) and are deleted
            180 days after that. Your reports are deleted with your account.
          </li>
          {connector && (
            <li>
              Connections to AI apps are deleted when you disconnect them, when you delete your account, or after 30 days
              without use. The app&apos;s own registration, which holds nothing about you, goes about a week after the last person disconnects (Claude&apos;s and ChatGPT&apos;s stay).
            </li>
          )}
          <li>
            If a role you shared was ever up on the board and you delete your account, we keep your handle from being
            chosen again for 12 months, by you or anyone else, so no one can pass as you. We keep only a scrambled code
            made from the handle with a secret key, and the day it ends: no email and nothing that links it to your
            posts. A daily clean-up then removes it.
          </li>
          <li>Sign-ins expire after 14 days; confirmation and reset links after 20 minutes and 1 hour.</li>
        </ul>

        <h2>Your choices</h2>
        <ul>
          <li>Turn reminder emails off at any time in Settings.</li>
          <li>Download everything we hold about you as a file from Settings.</li>
          <li>Delete your account in Settings. That permanently removes your account and every application from our database straight away. The scrambled code of your handle described above can stay, and Railway and {email === 'brevo' ? 'Brevo' : 'Resend'} clear their own logs and copies in their own time.</li>
          <li>
            Delete any role you shared, at any time, from My posts. When you delete your account, your board posts stay
            up as posted by deleted-user unless you choose to delete them too.
          </li>
        </ul>
      </WhenKnown>
      <p className="lone">
        <Link to="/">Back to the app</Link>
      </p>
    </article>
  )
}
