# Kazi Hakika

**Kazi Hakika: verified roles, tracked your way.**

A free job-application tracker with a community board of verified roles, built first for tech job seekers in Kenya. *Kazi hakika* means "verified work" in Kiswahili. The platform never promises anyone a job: it helps you keep track of your applications and spot fake ads.

> Status: early development. Live: the private tracker, the shared board and the "Is this job real?" checker. Also live: the context pack and the coaching rules download for any chatbot, the chat about the board (`ASSISTANT_ENABLED`), the chat on your own tracker (`ASSISTANT_TRACKER_ENABLED`) and the connector for Claude and ChatGPT (`CONNECTOR_ENABLED`). Built but switched off: Dira career check-ins (`DIRA_ENABLED`) and the launch pieces: invite-only sign-up (`INVITE_ONLY`), the terms page (`TERMS_PUBLISHED`), feedback and tip links, and daily usage totals (`DAILY_COUNTS_ENABLED`).

## See it

![A short tour: Home, the tracker as a board and as a list, the shared board and the job checker](docs/screenshots/tour.gif)

| Your tracker | The board | "Is this job real?" |
| --- | --- | --- |
| ![The tracker: roles in columns by stage, with what's due this week](docs/screenshots/tracker.png) | ![The board: roles other job seekers shared, each with its check result](docs/screenshots/board.png) | ![The checker: a pasted ad asking for a registration fee, marked likely a scam](docs/screenshots/checker.png) |

Made-up demo data (fictional companies, example.com links). There is no shared demo login: anyone could write into it, so the pictures stand in for one. To try it yourself, sign up at the live site or run it locally (below).

## What it does

- A home page (`/`, once signed in) with what is due next and how many roles are in each stage, and a profile page (`/profile`).
- A private tracker (`/applications`) for roles, stages, deadlines and notes, as a board or a list by stage, with a daily reminder digest.
- A public "Is this job real?" checker (`/check`): paste a link and/or the ad's text and get the same rule-based checks for everyone, with no account. Nothing pasted is stored.
- A shared board (`/board`) of roles people found, each run through those checks, reportable, and saved to your tracker in one tap. Moderators (`/admin`) review new posters and reported roles, correct what a role says, withdraw one or put it back, and load the NEA licensed-agency list. The checks' result is never set by hand. "Verified" means the automatic checks passed, or a moderator checked the role and said why; what didn't pass stays listed, and a role with a red flag stays Unverified. A new link or company runs the checks that depend on it again, and those on the ad's text run when it is pasted (used once, never stored). A new link without the text leaves them not checked. People can report a role, or the company behind it.
- Dira (`/dira`, off until `DIRA_ENABLED` is set): opt-in career check-ins every 4, 6 or 8 weeks, a timeline of how your direction changes, patterns from your own tracker, and wins, learnings and goals.
- Export everything as JSON, and delete your account for good.
- Context pack: a button that copies Markdown (coaching rules, pipeline summary, the role you picked) to paste into any chatbot. Nothing is sent anywhere. The same rules download as a file, and `/connect` explains both.
- Connector (on the live site; off until `CONNECTOR_ENABLED` is set): an OAuth 2.1 server and an MCP endpoint at `/mcp`, so a person's own Claude or ChatGPT can read and, with permission, update their tracker. `/connected-apps` lists and disconnects apps.
- Ask Kazi Hakika (`/ask`, on only while `ASSISTANT_ENABLED` is set): a chat that searches the board and checks job ads, answered by the visitor's own AI account ([how it works](#ask-kazi-hakika)).
- Ask about my applications (`/ask/tracker`, on the live site; off until `ASSISTANT_TRACKER_ENABLED` is set): the same on your own tracker, where you approve every change on a card ([how it works](#ask-about-my-applications)).

## Principles

1. The AI coaches; it never applies. Nothing here submits applications or emails employers.
2. We hold tracker data only. No CVs, no phone numbers, no model running on our side.
3. Private by default. Only you can see your applications.
4. Verification is rule-based and gives the same answer to everyone.
5. Free to use, cheap to run, with hard caps on every cost.
6. Everything works without AI.

## Architecture

One FastAPI service serves the API, the built React frontend and the MCP endpoint, alongside one Postgres database and one daily cron job.

| Layer | Choice |
| --- | --- |
| API | Python 3.15 (3.14+ supported), FastAPI, Pydantic v2 |
| Database | PostgreSQL, SQLAlchemy 2, Alembic, row-level security |
| Frontend | React + TypeScript (Vite), built into `app/static` |
| MCP | Official MCP Python SDK, streamable HTTP (stateless, JSON answers) at `/mcp`; own OAuth 2.1 server |
| Email | Resend or Brevo (HTTPS API, 5 s timeout), behind a daily send budget |

## Run it locally

Needs Python 3.14+ (the image and CI run 3.15), Node 22.22.2+ (the image builds on Node 26) and Docker (or any PostgreSQL 16+; production, CI and docker-compose run 18). A docker-compose volume made by an older Postgres can't be reused: `docker compose down -v` (deletes local data) and start again.

```bash
python -m venv .venv && . .venv/bin/activate
# The exact versions CI uses, check tools included, each checked against its hash
pip install -r requirements.txt -r requirements-dev.txt
pip install --no-deps -e .
cp .env.example .env

docker compose up -d db
# Create the tables and the kazi_app role as the database owner...
MIGRATIONS_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/kazi_hakika alembic upgrade head
# ...then let the app log in as kazi_app, a non-superuser, so row-level security applies.
docker compose exec db psql -U postgres -c "ALTER ROLE kazi_app LOGIN PASSWORD 'kazi_app'"

(cd web && npm ci && npm run build)   # builds the frontend into app/static
uvicorn app.main:app --reload
```

Open http://localhost:8000. For frontend work, run `npm run dev` in `web/` (it proxies `/api` to port 8000).

### Ask Kazi Hakika

![The chat: open roles from the board as links, then a pasted ad our checks mark as likely a scam](docs/screenshots/ask.png)

A chat on `/ask`, built with [AI Connect](https://github.com/TensorPass/aiconnect) and on only while `ASSISTANT_ENABLED=true`. We run no AI model and pay for none: the visitor connects their own AI account, before or during a conversation.

How a question travels:

1. The browser sends the question, our instructions and the list of tools to the visitor's own AI, not to our server.
2. The AI may ask for one of two tools: `search_board` or `check_job`. The browser calls our public endpoint, `POST /api/assistant/public/mcp`, which needs no account and can't read one.
3. The server answers with the same board and the same checks as `/board` and `/check`, on the same counters for each address. It keeps nothing.
4. The browser hands the result to the AI, which writes the answer. The page also shows our own check result beside it.

What keeps it safe, as the AI can be wrong or misled by a planted ad:

- Answers may link only to this site and to addresses the board returned. An answer with any other link is stopped, and a link a check flagged won't open.
- `check_job` opens only an address the visitor typed or the board returned, so an ad can't make the AI send the conversation somewhere inside a link. AI Connect's `mcp-check.mjs` still reports one finding, "check_job.url takes an address": it reads the tool's fields and can't see this guard in the page. That is known and accepted; every other check passes (`tests/assistant_calls.json` holds the calls).
- A question that orders the AI to drop or reveal its instructions is stopped before it is sent. AI Connect knows such orders in five languages; `web/src/ask/kiswahiliGuard.ts` adds Kiswahili, Sheng and the mix with English, and a few orders in English. It knows common forms of words, not meaning, so orders in other words get past it. Of 64 attacks written for it by the same AI that wrote the patterns (`web/src/ask/attacks.cases.ts`), the patterns stop 27: 23 of the 48 they were improved on, and 4 of the 16 that were set aside and tried once. They stop none of the 64 ordinary questions written to look like attacks. Of 54 more, aimed at each pattern, a first version stopped 12: those were narrowed, and none of 50 fresh ones was stopped after that. Every attack that gets through is in that file with what stands in its place: the instructions are public in this repository, the tools reach only public roles and the person's own rows, every change waits on a card, no answer can link to an address of the AI's, and our own verdict is shown under the answer. `web/e2e/obeys.e2e.ts` tests those with an AI that does all an attack asks. What none of this can prevent is an AI that says something false, so the page shows our own results beside its words.
- An AI that isn't sure is told to say so, ask, and give a next step instead of guessing, and to change nothing in the tracker. If it looks something up and then says nothing, the page says that. The tests use a scripted AI: they show what the page does, not whether a real model follows the instructions. Only an evaluation with real models can, and [the one so far](docs/assistant-eval.md) has no question of that kind.
- The Kiswahili and Sheng here (one suggested question in each chat, the guard and the evaluation's questions) are a first version, written by an AI and not yet reviewed by someone who speaks them. The review is planned for later.
- The page policy (CSP) allows AI Connect's addresses only while the chat is on.

The TensorPass site key (public, `web/src/ask/siteKey.ts`) adds a few free answers a day, before the visitor connects an account, and TensorPass's sign-in. The models behind the free answers may learn from the questions, and the page says so.

### Ask about my applications

![The chat on the tracker: a card shows a role's notes now and after the change, with Approve and Decline](docs/screenshots/ask-tracker.png)

A second chat, on `/ask/tracker`, reads and changes the person's own tracker. It is on at the live site since 29 December 2026, and closed anywhere else until `ASSISTANT_TRACKER_ENABLED=true` (which counts only while the first chat is on): it has privacy wording of its own. Its endpoint, `POST /api/assistant/mcp`, takes the site's own session cookie and CSRF token, and offers seven tools: the two above, three that read the tracker and two that add or change a role.

- **You approve every change.** A card shows what is there now and what would replace it, looked up by the page, not told by the AI. Approve works only once the old values are in sight, and what would be removed is said in a sentence. Nothing can be deleted or shared from the chat.
- **One approval, one change.** Every call carries a key, stored with the write in one transaction, so the copies a browser sends by itself, or a retry after a lost connection, change nothing twice. The same change approved again is a new call and goes through.
- **Nothing for the next person.** Each call carries the token of the sign-in the chat began in, so it can never land in someone else's tracker. Signing out, in any tab, removes what was said and disconnects the AI account (`web/e2e/leaving.e2e.ts` proves it: Back button, reopened tab, second person).
- **No free answers here,** as the models behind them may learn from what they are sent.

How good are the answers? [`web/eval`](web/eval/README.md) asks 27 questions in the real page and scores the tools called, the words and what changed in the tracker. In the first run, on 29 December 2026, Claude Haiku 5.5 passed 73 of 81 as scored that day. Our own page had kept 7 answers back, 3 of them counted as passes: 70 of 81 under the rule made after it. That fault has been fixed since, but no real model has been run on the fixed version, and a run with a second model ran out of credit. [The full report](docs/assistant-eval.md) has every failure.

To try both with a scripted AI, made-up roles and no cost, build the site, then run the browser tests against a scratch site (they need Google Chrome):

```bash
(cd web && npm run build)
TEST_ADMIN_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres python -m tests.ask_site 8123 &
(cd web && npm run test:e2e)
```

### Privacy model

Each user's rows are protected twice: every query filters by the signed-in user, and Postgres row-level security (`FORCE`d, so it applies to the table owner too) only shows rows whose `user_id` matches `app.user_id`. That setting is made transaction-local at the start of every transaction, so a pooled connection never carries one user's identity into another request. Each connection also sets a 5 s `statement_timeout` and a 15 s `idle_in_transaction_session_timeout`: the code never keeps a transaction open while it waits on another site or the email provider, and Postgres ends one that is left idle. The app connects as `kazi_app`, which is not a superuser, cannot bypass RLS and owns no tables. For that role, stage history is append-only: it can add events but not change or delete them (deleting an application or account still removes them by cascade).

RLS covers the tracker tables (`applications`, `stage_events`), Dira's (`checkins`, `entries`, `maps`, `map_snapshots`, `map_suggestions`), the connector's (`oauth_grants`, `oauth_codes`, `oauth_tokens`) and the chat's (`assistant_writes`: for a day, which change each approved call made), all `FORCE`d. The board (`board_roles`) has its own policies: anyone reads approved posts that are verified or unverified, posters see their own whatever their status, only admins and the daily job change a post's status, and posters delete only their own. Reports (`reports`, `FORCE`d) are seen only by the reporter and admins; a trigger keeps each post's report count and hides it at three reports. Reports about a company (`company_reports`, `FORCE`d) are seen by the same people only and change no post; an admin clears them, or the daily job after 180 days. A post a moderator withdrew is hidden the same way, with the time, and its poster sees which of the two it was. Who edited a post, and when (`board_edits`, `FORCE`d), is seen only by admins and whoever made the edit; only an admin can note one, under their own name, and nobody can change it. A moderator may confirm a post the checks didn't pass: the reason is public on the post, the post is shown as verified beside what didn't pass (never one with a red flag), the stored status and checks stay as they were (`BoardRole.label` works out what is shown), and a trigger lets only an admin set it and ends it when the link or company changes or the post is newly flagged; a warning that wasn't there when it was confirmed, such as a dead link, ends it too. Who confirmed it, and when (`board_confirmations`, `FORCE`d), has the same rules as edits. The licensed-agency list (`nea_agencies`, `FORCE`d) is read by everyone and replaced only by admins. Invite codes (`invites`, `FORCE`d) are seen and made only by admins; before sign-in, a sign-up can read and use only the one row whose hash matches the code it presented, and the app can change only a code's use count and end date. The handles of deleted accounts (`handle_blocks`, `FORCE`d) are kept as a keyed code and an end date: a request sees only the one row whose code it presents, only the daily job sees the rest, and nobody can lift a block early. `daily_counts` has no RLS on purpose: it holds one total per day and kind, nothing about anyone, and only `/admin` shows it. Admin rights come only from the `ADMIN_EMAILS` variable, applied by the owner on start: `kazi_app` has no privilege to write `users.is_admin` (nor `users.handle_shown`, set by a trigger when a post first goes up), and the policies also require a confirmed email. The daily job declares itself per transaction (`app.job`), like `app.user_id`. The account tables (`users`, `sessions`, `auth_tokens`) have to be read before anyone is signed in (to log in, or to check a session or reset link), so they're guarded by the code alone: only the auth and account endpoints touch them, always by the signed-in user's ID or by a hashed token.

Logs never hold request bodies, email addresses or database values: database errors are logged by SQLSTATE and constraint name only. The plain-language notice for users is at `/privacy`.

### Accounts and sessions

- Passwords are hashed with argon2id (19 MiB, OWASP's minimum profile, sized for a 512 MB service).
- Sessions are random 256-bit tokens in an HTTP-only, SameSite=Lax cookie (Secure and `__Host-` prefixed in production). The database stores only their SHA-256.
- Every state-changing request needs the session's CSRF token in `X-CSRF-Token`, must be JSON, and is refused if the browser says it came from another origin.
- Sign-up and password reset answer the same way whether or not an email has an account. Unknown emails take the same hashing time on login.
- Rate limits: 5 failed logins a minute per IP (successful ones don't count, since many people share an address on mobile data); failed logins 10 an hour per account from one IP and 50 an hour per account overall (successful logins never count, so others can't lock you out from elsewhere); sign-up 5 an hour per IP; reset 3 an hour per email; a new confirmation link 3 an hour and 6 a day per person.
- Handles: public, chosen once in Settings after the email is confirmed, and never changed (the server refuses a second choice).
- Links in emails: a confirmation link works for 20 minutes, a password-reset link for 1 hour. Each works once, a new one stops the older ones, only a hash is stored, and the token sits in the URL fragment so it never reaches server logs. A reset signs you out everywhere and disconnects every app.

### Daily reminders

`python -m app.jobs.daily` runs once a day as a Railway cron service (`0 3 * * *`, which is 06:00 in Nairobi). It sends each opted-in user with a confirmed email one digest of deadlines in the next 3 days, oldest sign-ups first if the email budget runs short. Then it clears expired sessions and tokens, logs counts and exits. A user is marked before their email goes out, so a re-run never sends a second digest the same day. A failed send is unmarked and tried again next run. If three sends fail in a row (the email provider is likely down), it stops sending, still does its clean-up, and exits with an error so Railway shows the run as failed. There is no scheduler or loop inside the web service.

With Dira on, users whose check-in is due get a reminder: inside that day's digest if they get one (still one email a day), otherwise a link-only email from the budget left after the digest reserve, once per check-in period. The job also looks after the board: it re-checks up to 200 links a day (4 at a time, inside a 10-minute cap), archives roles past their deadline (or 60 days old without one) and deletes archived roles after 180 days.

The same job deletes accounts whose email was never confirmed and which was never used (no roles, check-ins, entries, map or suggestions for one, posts, reports or connected apps), 30 days after sign-up, and clears handle blocks that have ended. Signed-in users can see what their next digest would hold under Settings (`/api/account/digest-preview`), and the export in Settings includes their account, applications, stage history, active sign-ins and connected apps.

### Job checks and outbound requests

The rules live in `app/services/verify.py` as pure functions (no AI). The only code that requests user-supplied URLs is `app/services/lookups.py`: http(s) on ports 80/443, every hop resolved first and refused unless all its addresses are public, the request pinned to the checked address with the real name in Host and TLS, a 5-second deadline, at most 3 redirects, no bodies read for link checks. Domain age comes from RDAP via rdap.org (which covers `.ke` through KENIC), cached 7 days per domain. Lookups are capped at 20 an hour per person (or IP) and 600 an hour overall; past a cap the checks still run with those facts marked unknown. Nothing about URLs or ad text is logged.

### The connector (OAuth and MCP)

On at the live site since 29 December 2026; off by default. While `CONNECTOR_ENABLED` is off, the OAuth endpoints, `/mcp` and the discovery documents don't exist (404) and the MCP SDK isn't imported. Listing and disconnecting connected apps always works.

- OAuth 2.1 (`app/services/oauth.py`): open registration (RFC 7591) for public clients only, authorization code with PKCE S256, refresh, revocation (RFC 7009), discovery (RFC 8414, RFC 9728), `iss` in every answer (RFC 9207), tokens bound to `<BASE_URL>/mcp` (RFC 8707). Written against the MCP 2026-07-28 authorization spec.
- Registered names and addresses are untrusted: names are cleaned to one printable line, redirect URIs must be https with a real host name (or http on this computer) and match as exact strings, with no exception for loopback ports. Logos, contacts and other URLs are never stored or fetched. The consent screen shows the address the answer goes to. A bad request never redirects the browser by itself.
- Codes: hashed, 2 minutes, single use (any attempt uses it up; a replay revokes what it gave). Access tokens 1 hour, refresh tokens 30 days, rotated on every use; a reused one ends the connection. The database grants stop the app from ever changing a registered URI, a grant's scopes, owner or audience, or a token's expiry.
- A presented code or token is looked up in a session that can read only the row with that hash (`app.token_hash`); every change happens in a session bound to its owner.
- Scopes: `tracker:read`, `tracker:write`, `board:write` and, only while Dira is on, `compass:read` and `compass:write`. People tick what they allow: `tracker:read` starts ticked, everything else starts unticked, and the server grants only what was asked for and ticked. Every tool checks its scopes at the door (403 challenge) and again when it runs.
- MCP (`app/mcp/`): one POST, one JSON answer, in both the handshake (2025) and stateless (2026-07-28) protocol eras. No sessions, GET stream or subscriptions, so nothing is held open and the service sleeps when idle. Host and Origin are checked first; CORS is open only to `MCP_ALLOWED_ORIGINS`, without cookies, and only here. Eight tools, and four more while Dira is on (`get_direction`, `list_entries`, `add_entry`, `suggest_map_nodes`); none applies for a job, emails anyone or deletes anything. For an outside app, `check_job` opens a link only if exactly that address is on the board: otherwise an ad could make the AI put what it read in the tracker into an address and have this server open it. Every other check still runs, and the result says why the link wasn't opened. With `board:write`, which starts unticked, the link of a role shared on the board is opened. `app/mcp/rules.md` is the one source of the coaching rules; rule 10, about Dira, is told only while Dira is on.
- Caps: 1,000 registered apps (30 an hour per address, 300 an hour overall; never-connected ones go after a day, or after an hour if the table is full; others a week after the last person disconnects). Claude and ChatGPT share one registration each, known by their exact return address, and skip these caps, so a flood of registrations can't stop people connecting them, 20 connected apps and 10 open codes per person, 60 tool calls a minute and 2,000 a day per person, 10 checks a minute, 30 entries and 10 map suggestion calls an hour, 50 map suggestions waiting, the site's own 10 posts a day (50 for an admin) and 20 lookups an hour, 4 tools running at once, 30 s a request.

To switch it on: set `CONNECTOR_ENABLED=true` on the web service. Nothing else is needed. Switching it off stops every app at once. `tests/test_mcp_client.py` runs the official client end to end against a real local server. On 29 December 2026 the live connector was tried by hand in Claude with read access only: it answered from the tracker, and a change was refused. Write access, disconnecting and ChatGPT haven't been tried by hand.

## Checks

```bash
ruff check . && ruff format --check . && mypy app tests scripts
TEST_ADMIN_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres pytest -q
(cd web && npm run lint && npm run typecheck && npm test)
```

## Dependencies

Dependabot raises security fixes as soon as an advisory lands, plus weekly update PRs: minor and patch updates are grouped, and each major update comes as its own PR. Nothing is ignored. Every update gets applied, along with whatever code it breaks, and goes through all the checks above before it ships. If an update can't be done yet, the reason goes on its PR. `requirements.txt` pins the exact versions the image installs, each with its files' sha256 hashes so pip refuses any other file, and CI runs `pip-audit` on it. `requirements-dev.txt` does the same for the check tools CI runs (pytest, ruff, mypy, pip-audit and what they pull in), so a new tool release can't change CI's verdict overnight, and `requirements-secrets.txt` for the secret scan. Releases are taken once they're at least 7 days old.

## Deploy (Railway)

Live at https://kazi-hakika.up.railway.app (Railway project `kazi-hakika`, region europe-west4, Amsterdam).

The services, their build, region, limits, cron schedule and domain are defined in code in `.railway/railway.ts` (Railway's config files, `railway.toml`/`railway.json`, are no longer read after 2026-12-01). Variables are unmanaged: the file never sets or deletes them, so secrets stay out of the repo. To change the setup, edit the file and run, from the repo root with Node 22.18+ built with TypeScript support (e.g. the official Node 24 build):

```bash
(cd .railway && npm ci)
railway config plan     # read every line; stop if it deletes anything
railway config apply    # see the warning below first
```

> [!WARNING]
> **Don't run `railway config apply` while the plan shows a Postgres sleep change.** Railway CLIs 5.71 to 5.81 planned `~ Update Postgres deploy.sleepApplication (true → null)` on every run, because the IaC SDK's `postgres()` can't hold that setting (SDK 3.20.3 to 3.26.0 take only a region and a volume). CLI 5.89.4 no longer plans it (checked 2026-12-24). If a plan shows that line, applying would switch Postgres sleep **off**, and Postgres would then be billed around the clock.
>
> Apply has no flag to leave one change out. If the plan shows that line, answer **no** when apply asks to confirm (and never pass `--yes`): nothing is changed. If another change has to go out anyway, apply it, then turn sleep back on for Postgres straight away: dashboard → Postgres → Settings → Serverless on, or Railway's GraphQL `serviceInstanceUpdate` mutation with `sleepApplication: true` for the Postgres service, followed by `railway redeploy --service Postgres`. Check afterwards that Railway has `true`: `railway api` with the `serviceInstance` query for the Postgres service shows `sleepApplication`.

Two services and one database, all built from the same `Dockerfile`:

| Service | Start command | Settings |
| --- | --- | --- |
| web | `scripts/start-web.sh` (the image default) | Serverless on (sleeps when idle), 0.5 vCPU / 512 MB replica limits, health check `/health` |
| daily | `python -m app.jobs.daily` | Cron schedule `0 3 * * *` (06:00 in Nairobi). It runs, sends, exits |
| Postgres | Railway Postgres | Serverless on (sleeps when idle; the IaC SDK can't set this for a database, so it was set once through Railway's API) |

No Railway usage limit is set, soft or hard: the owner's choice, as a limit could put the site on hold until the next payment. Usage is kept down in the code and the service settings instead (below).

Variables:

| Variable | web | daily |
| --- | --- | --- |
| `ENVIRONMENT` | `production` | `production` |
| `DATABASE_URL` | the `kazi_app` URL (see below) | the `kazi_app` URL |
| `MIGRATIONS_DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (owner) | not set |
| `SECRET_KEY` | long random string (changing it frees every blocked handle, see below) | same |
| `BASE_URL` | `https://<your-app>.up.railway.app` | same |
| `KAZI_APP_DB_PASSWORD` | random, 64 hex characters | `${{web.KAZI_APP_DB_PASSWORD}}` |
| `TRUSTED_PROXY_HOPS` | `1` (required in production) | `1` |
| `RESEND_API_KEY` or `BREVO_API_KEY`, and `EMAIL_FROM` | one key only (both set stops the start) | same |
| `ADMIN_EMAILS` | comma-separated, at most 5 (yours) | not set |
| `DIRA_ENABLED` | `true` once `/support` lists real contacts | same as web |
| `ASSISTANT_ENABLED` | `true` to open the chat at `/ask` (the owner's decision; unset means off) | not needed |
| `ASSISTANT_TRACKER_ENABLED` | `true` to open the chat on people's own trackers too; counts only while the one above is on | not needed |
| `CONNECTOR_ENABLED` | `true` to let people connect AI apps (the owner's decision; unset means off) | not needed |
| `MCP_ALLOWED_ORIGINS` | not needed (defaults to claude.ai and chatgpt.com) | not needed |
| `INVITE_ONLY` | `true` to let only people with an invite code sign up (codes are made on `/admin`) | not needed |
| `TERMS_PUBLISHED` | `true` once the owner has approved the wording at `/terms` | not needed |
| `FEEDBACK_URL` | an `https://` form or a `mailto:` address, shown in the footer | not needed |
| `TIP_URL_KENYA`, `TIP_URL_INTERNATIONAL` | `https://` tip pages, shown at `/tips` | not needed |
| `DAILY_COUNTS_ENABLED` | `true` to keep one total a day per kind of use, shown on `/admin` | not needed (it only deletes old totals) |

When an account is deleted, its handle can't be chosen again for 12 months if one of its posts was ever up on the board, also if that post is gone by then. What is kept is an HMAC of the handle made with `SECRET_KEY` and the end date, nothing else. Changing `SECRET_KEY` makes every kept code match nothing, so those handles are free at once (their rows still go when they end); nothing else is lost. Posts deleted before migration 0012 left no trace, so an account whose only posts went before it counts as never having posted.

Email goes through Resend if `RESEND_API_KEY` is set, or Brevo if `BREVO_API_KEY` is set; setting both stops the start (the old deploy keeps serving), so the provider is never a guess. With neither, emails are logged as not sent. Until a domain is verified in Resend, `EMAIL_FROM` can only be Resend's test sender (`onboarding@resend.dev`), and it delivers only to the Resend account owner's own address. Brevo sends only from a sender or domain verified in its dashboard (Senders, domains and dedicated IPs), so `EMAIL_FROM` must be that address, as `Name <address>` or the bare address (left at Resend's test sender, a Brevo key stops the start). Real users need a verified domain either way (Phase 4). `/privacy` names the provider whose key is set. With Brevo it also says that opens and link presses aren't linked to a person, which holds only while "Anonymous email tracking" is on in Brevo (Settings, Automations, Transactional emails, Tracking): the app can't see that setting, so keep it on.

If emails don't arrive, look in the service's log for `email failed (kind=...)`. It gives the reason in our words, never the provider's reply or anyone's address:

- `refused our key or this server's address (401)`. Either the key is wrong, was deleted or belongs to another account; or, with Brevo, it blocks IP addresses it doesn't know (Settings, Security, Authorized IPs), even with a right key. Railway's outgoing address can change, so allowing one address lasts only until it does; with the blocking off, the key alone protects the account.
- `returned 400` or `403`: most often `EMAIL_FROM` isn't a verified sender or domain. `402` or `429`: the provider's own allowance is used up.
- A name such as `ReadTimeout` or `ConnectError`: the provider couldn't be reached in 5 seconds.
- `email refused: daily budget of ... used up`: our own cap (below), until midnight UTC.

Every Phase 4 setting above starts off: until set, sign-up is open, `/terms` and `/tips` don't exist, no footer links show and nothing is counted. `/privacy` follows them (it says what is counted only while `DAILY_COUNTS_ENABLED` is on).

`scripts/start-web.sh` gets the database ready with `python -m app.prepare` (one process, because this runs on every wake with someone waiting): it waits for the database, migrates to the newest version as the owner, sets the `kazi_app` role's login password from `KAZI_APP_DB_PASSWORD` (`python -m app.app_role`), applies `ADMIN_EMAILS` to `users.is_admin` (`python -m app.admins`: listed accounts become admins once their email is confirmed, everyone else loses admin), puts today's list of hiring platforms to the roles already on the board (`app.relink`: nothing is looked up, only what changed is written, and a failure doesn't stop the start), then unsets `MIGRATIONS_DATABASE_URL` before starting the server, so the running app never holds the owner's password. Generate `KAZI_APP_DB_PASSWORD` once (64 hex characters, so it needs no URL escaping) and build `DATABASE_URL` from it: `postgresql://kazi_app:${{KAZI_APP_DB_PASSWORD}}@${{Postgres.PGHOST}}:${{Postgres.PGPORT}}/${{Postgres.PGDATABASE}}`. To rotate it, change the variable and redeploy web (daily references web's value).

### Backups and restore

Users' trackers live only in Postgres, so:

- Turn on backups for the Postgres volume in Railway (service → Backups) if the plan offers them, and note the schedule and how many are kept. If it doesn't, take the manual dump below at least weekly.
- Before any migration that changes or drops data, take a dump by hand. Postgres has no public TCP proxy on purpose, so there is no `DATABASE_PUBLIC_URL` to dump from; `railway connect Postgres` opens a psql shell over SSH, which is fine for looking but doesn't make a dump. Either run pg_dump inside the Postgres service over Railway SSH (needs an SSH key on your Railway account): `railway ssh --service Postgres -- sh -c 'pg_dump -U "$PGUSER" -d "$PGDATABASE" --format=custom' > ~/kazi-backups/kazi-$(date +%F).dump`, or switch on a TCP proxy for Postgres just for the dump, run `pg_dump --format=custom "$DATABASE_PUBLIC_URL" > ...` and switch the proxy off again straight after. Either way, check the dump with `pg_restore --list` before relying on it. Keep dumps outside the repo and somewhere private: they hold emails and notes (`*.dump` is git-ignored as a safety net).
- Restore into an empty database with `pg_restore --no-owner --dbname "$TARGET_URL" kazi-YYYY-MM-DD.dump`, then run `alembic upgrade head` and give `kazi_app` its password again.
- Users can always download their own data from Settings.

Smoke test after each deploy: `python scripts/smoke_test.py https://<your-app>.up.railway.app`. It signs up a throwaway account, adds an application due tomorrow, checks the digest preview lists it, checks the security headers, and deletes the account again (one sign-up email from the day's budget). While `INVITE_ONLY` is on it checks only that a sign-up without a code is refused and skips the account steps, so it never uses an invite place.

### Secrets

Secrets come only from environment variables; `.env` is git-ignored. CI runs detect-secrets against `.secrets.baseline`, which lists the reviewed local-development placeholders (localhost database URLs, test passwords), so any new secret fails the build. After adding a deliberate placeholder, refresh the baseline with `detect-secrets scan --baseline .secrets.baseline --exclude-files '^web/package-lock\.json$'` and review it with `detect-secrets audit .secrets.baseline`.

## Cost guardrails

The target is about $5 a month on Railway's Hobby plan, with hard caps so a bug can't produce a large bill:

- One web service and one Postgres, both sleeping when idle, and one cron job that exits. No in-process schedulers or loops. A request wakes whatever is asleep: the start script waits up to 90 s for the database (`app/wait_db.py`), and every new database connection, the daily job's included, retries for `DB_WAKE_SECONDS` (30), so the first request after a quiet spell is slower instead of failing.
- Request bodies capped at 64 KB; notes at 5,000 characters; lists paginated at 50 (Dira's entries at 100); at most 2,000 applications per user.
- Email budget: at most 90 emails a UTC day with Resend (free: 100 a day) or 270 with Brevo (free: 300 a day). `EMAIL_DAILY_LIMIT` sets another number, from 0 (send nothing) up to the provider's free allowance, never above it. Each email is counted in a short transaction of its own before it goes out, so no send (or request) waits on another's provider call; a failed send gives its place back, so it uses no budget, and the one past the limit is refused and logged. Sign-up and reset emails leave `EMAIL_DIGEST_RESERVE` (30) for the morning reminders, and each address gets at most one sign-up email a day. A reserve as big as the limit would leave sign-up and reset emails nothing, so the app refuses to start with one (a limit of 0, sending nothing at all, is allowed).
- Board: 10 posts a day per person (50 for an admin), 20 reports a day, 120 board reads a minute per IP; checker: 10 checks a minute per IP; outbound lookups as above; the daily job re-checks at most 200 links.
- Connections: 30 s for a request body, 15 s and 64 KB for its headers (`app/server.py`), 64 connections.
- Connector: the caps above; `/mcp` holds no streams and runs no timers, and the daily job purges expired codes, tokens, connections and unused apps. Context packs: 60 an hour per person.
- Dira: at most 60 check-ins and 2,000 entries per person; a map of at most 120 items, 200 links and 32 KB, with 24 copies of it; reminders only from the budget outside the digest reserve.

## License

MIT, see [LICENSE](LICENSE).
