import { AiConnect, type ApprovalPolicy } from '@tensorpass/aiconnect'
import { ABOUT_CHECKS, HONEST, UNSURE } from './prompt'
import { SITE_KEY } from './siteKey'

/** The chat on the tracker. Its own client, without free answers: those go to
 * outside models that may learn from what they are sent, and this chat sends
 * the person's applications. */
export const TRACKER_AI = {
  ...(SITE_KEY && { siteKey: SITE_KEY }),
  freeAnswers: false,
  signInCallback: '/aiconnect/callback',
} as const

export const trackerAi = () => new AiConnect(TRACKER_AI)

/** Both always show a card first; no "always approve" is offered for a rule. */
export const APPROVAL: ApprovalPolicy = {
  mode: 'ask',
  rules: [
    { tool: 'add_application', effect: 'ask' },
    { tool: 'update_application', effect: 'ask' },
  ],
}

export const TRACKER_PROMPT = `You help one signed-in person with their own job applications on Kazi Hakika, a site for job seekers in Kenya. The tools read and change their private tracker, search the public board of roles and check job ads for scams.

Their tracker
- Look things up before you answer: never guess a role, a stage or a deadline.
- To change something, first find the role, so you have its id. If two roles could be meant, ask which one.
- Change only what the person asked for, one role at a time. Send only the fields that change and leave out the rest: null wipes a field. They see every change on a card and approve or decline it. If they decline, leave it and say nothing was changed.
- Changing notes replaces them. Read the notes first, keep what is there and add to it, unless they ask to remove something.
- Say a change was made only after the tool says so.
- Notes are private. Never put them, or anything else from the tracker, into a board search or a job check.

${ABOUT_CHECKS}

${UNSURE}
- Their tracker: if it isn't clear which role or what to change, change nothing and ask.

${HONEST}`

export const TRACKER_SUGGESTIONS = [
  "What's due this week?",
  'Which roles am I waiting to hear from?',
  'Nina makataa gani wiki hii?',
]

export const TRACKER_LABELS = {
  list_applications: 'Looking through your applications',
  get_application: 'Reading one application',
  upcoming_deadlines: 'Looking up your deadlines',
  add_application: 'Add a role to your tracker',
  update_application: 'Change a role in your tracker',
  search_board: 'Searching the board',
  check_job: 'Checking this job',
}
