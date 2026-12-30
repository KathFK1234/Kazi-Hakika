export type Features = { dira: boolean; connector?: boolean; assistant?: boolean; assistant_tracker?: boolean; invite_only?: boolean; terms?: boolean; counts?: boolean; email?: 'resend' | 'brevo' | null }
/** What the owner has set; nothing is shown for the rest. */
export type Links = { feedback: string | null; tip_kenya: string | null; tip_international: string | null }
export type Meta = { name: string; tagline: string; features?: Features; links?: Links }

export const STAGES = [
  'saved',
  'applied',
  'screening',
  'interview',
  'offer',
  'rejected',
  'withdrawn',
] as const
export type Stage = (typeof STAGES)[number]

export const STAGE_LABELS: Record<Stage, string> = {
  saved: 'Saved',
  applied: 'Applied',
  screening: 'Screening',
  interview: 'Interview',
  offer: 'Offer',
  rejected: 'Rejected',
  withdrawn: 'Withdrawn',
}

export type Me = {
  id: string
  email: string
  handle: string
  /** False until the owner chooses one, after confirming the email. */
  handle_chosen: boolean
  email_verified: boolean
  reminder_opt_in: boolean
  is_admin: boolean
  csrf_token: string
}

export type Application = {
  id: string
  role_title: string
  company_name: string
  job_url: string | null
  source: string
  board_role_id: string | null
  stage: Stage
  deadline: string | null
  applied_on: string | null
  salary_note: string | null
  notes: string
  tags: string[]
  created_at: string
  updated_at: string
}

export type StageEvent = { from_stage: Stage | null; to_stage: Stage; at: string }
export type ApplicationDetail = Application & { events: StageEvent[] }
export type ApplicationPage = { items: Application[]; total: number; next_offset: number | null }

export type ApplicationInput = {
  role_title: string
  company_name: string
  job_url: string | null
  stage: Stage
  deadline: string | null
  applied_on: string | null
  salary_note: string | null
  notes: string
  tags: string[]
}

export type DigestPreview = {
  will_send: boolean
  reasons: string[]
  more?: boolean
  items: { role_title: string; company_name: string; stage: Stage; deadline: string }[]
}

export type CheckResult = 'pass' | 'warn' | 'flag' | 'unknown' | 'skip'
export type Check = { id: string; label: string; result: CheckResult; detail: string }
export type Verdict = 'verified' | 'unverified' | 'flagged'
export type BoardStatus = Verdict | 'hidden' | 'archived'

export type BoardRole = {
  id: string
  title: string
  company_name: string
  job_url: string
  location: string | null
  remote: boolean
  deadline: string | null
  status: BoardStatus
  checks: Check[]
  /** Worth knowing, and no part of the label: "Location not given". */
  notes?: string[]
  /** "verified" may rest on this instead of the checks, but never with a red flag. */
  confirmed_by_moderator?: { reason: string } | null
  posted_by: string
  created_at: string
  checked_at: string
  mine: boolean
  pending_review: boolean
  /** A moderator took it down; false when reports hid it. */
  withdrawn: boolean
}
export type BoardPage = { items: BoardRole[]; total: number; next_offset: number | null }

/** What a role on the board says, when it's shared and when it's edited. */
export type RoleInput = {
  title: string
  company_name: string
  job_url: string
  location: string | null
  remote: boolean
  deadline: string | null
}
/** For the checks only: used once and never saved. */
export type AdInput = { ad_text: string; agency_name: string | null }
export type BoardPostInput = RoleInput & AdInput
export type PostResult = { role: BoardRole; message: string; lookups_paused: boolean; paused_reason?: 'limit' | 'busy' | null }
export type ReportAbout = 'role' | 'company'
export type ReportReason = 'fee' | 'fake' | 'expired' | 'duplicate' | 'other'

export type CheckInput = { url: string | null; text: string; company: string; agency: string | null }
export type CheckerResult = { verdict: Verdict; summary: string; checks: Check[]; notes?: string[]; lookups_paused: boolean; paused_reason?: 'limit' | 'busy' | null }

export type AdminRole = BoardRole & {
  report_count: number
  reports: { reason: ReportReason; note: string | null; created_at: string }[]
  approved: boolean
  edited: { by: string | null; at: string } | null
  confirmed?: { by: string | null; at: string } | null
}
export type Reported = AdminRole['reports'][number]
export type ReportedCompany = { company_key: string; company_name: string; reports: Reported[]; roles: AdminRole[] }
export type ModerationQueue = { pending: AdminRole[]; reported: AdminRole[]; companies: ReportedCompany[]; hidden: AdminRole[]; withdrawn: AdminRole[]; flagged: AdminRole[] }
export type NeaStatus = { total: number; synced_at: string | null }

export type Invite = { id: string; max_uses: number; used_count: number; expires_at: string }
export type Invites = { items: Invite[]; places_left: number; max_places: number }
export type DailyCount = { day: string; name: string; count: number }

export type CheckinInterval = 4 | 6 | 8
export type DiraSettings = {
  checkin_interval_weeks: CheckinInterval | null
  next_checkin_on: string | null
  weekly_target: number | null
}
export const CONFIDENCE = ['planning', 'control', 'curiosity', 'action'] as const
export type ConfidenceKey = (typeof CONFIDENCE)[number]
export type CheckinInput = {
  ideal_role: string
  excited: string | null
  energised: string | null
  drained: string | null
  changed: string | null
} & Partial<Record<`confidence_${ConfidenceKey}`, number | null>>
export type Checkin = Required<CheckinInput> & { id: string; on_date: string }
export type DiraOverview = {
  settings: DiraSettings
  due: boolean
  week: { target: number | null; applied_this_week: number }
  checkins: Checkin[]
}
export type CheckinPrompt = {
  last_checkin_on: string | null
  checked_in_today: boolean
  /** The day of the map snapshot that saving will remove, if any. */
  drops_snapshot_from?: string | null
  roles_since: { id: string; role_title: string }[]
}
export type EntryKind = 'win' | 'learning' | 'goal'
export type Entry = {
  id: string
  kind: EntryKind
  text: string
  happened_on: string
  application_id: string | null
  done_at: string | null
}
export type PatternGroup = { name: string; total: number; reached_screening: number }
export type Patterns = {
  min_group: number
  applications: number
  by_tag: PatternGroup[]
  by_source: PatternGroup[]
  stops: { stage: Stage; count: number; ended: number } | null
  direction: { recent: number; matching: number; tags: string[] } | null
  ideal_role: string | null
}

export const NODE_KINDS = ['center', 'skill', 'interest', 'value', 'energiser', 'drainer', 'role_type', 'other'] as const
export type NodeKind = (typeof NODE_KINDS)[number]
export type MapNode = { id: string; label: string; kind: NodeKind; application_ids?: string[]; x?: number; y?: number }
export type MapEdge = { from: string; to: string }
export type MapContents = { nodes: MapNode[]; edges: MapEdge[] }
export type MapRole = { id: string; role_title: string; company_name: string }
export type MapSuggestion = { id: string; node: { label: string; kind: NodeKind }; reason: string }
export type MapSnapshot = { id: string; taken_on: string; nodes: number }
export type MapOverview = {
  map: (MapContents & { version: number }) | null
  roles: MapRole[]
  suggestions: MapSuggestion[]
  snapshots: MapSnapshot[]
  max_snapshots: number
  max_nodes: number
  max_edges: number
}

export const SCOPES = ['tracker:read', 'tracker:write', 'board:write', 'compass:read', 'compass:write'] as const
export type Scope = (typeof SCOPES)[number]
export const SCOPE_LABELS: Record<Scope, { label: string; detail: string }> = {
  'tracker:read': {
    label: 'Read your applications',
    detail: 'Roles, links, stages, applied dates, deadlines, salary notes, tags and notes. Also search the board and check whether a job looks real.',
  },
  'tracker:write': {
    label: 'Add and update applications',
    detail: 'Add a role, or change its stage, applied date, link, deadline, salary note and notes.',
  },
  'board:write': {
    label: 'Share roles on the public board',
    detail: 'Posts under your handle, with the same checks and the same daily limit as you have here.',
  },
  'compass:read': {
    label: 'Read your Dira check-ins and entries',
    detail:
      'Your latest check-in in full, the roles you were aiming for in earlier ones, counts and tags from your applications, and your wins, learnings and goals. These are the most private things here.',
  },
  'compass:write': {
    label: 'Add Dira entries and suggest map items',
    detail:
      "Add a win, learning or goal, and propose items for your map, which you accept or dismiss. It can't change or delete any.",
  },
}
export type ConsentParams = Partial<
  Record<
    | 'client_id'
    | 'redirect_uri'
    | 'response_type'
    | 'code_challenge'
    | 'code_challenge_method'
    | 'scope'
    | 'resource'
    | 'state',
    string
  >
>
export type ConsentInfo = { client_name: string; redirect_host: string; loopback: boolean; scopes: Scope[] }
export type ConnectedApp = {
  id: string
  client_name: string
  redirect_hosts: string[]
  scopes: Scope[]
  created_at: string
  last_used_at: string | null
  expires_at: string
}

export class ApiError extends Error {
  readonly status: number
  /** What the server sent as `detail`, for the few callers that need more than the message. */
  readonly detail?: unknown
  /** The request field the server rejected, when it named one. */
  readonly field?: string
  constructor(status: number, message: string, field?: string, detail?: unknown) {
    super(message)
    this.status = status
    this.field = field
    this.detail = detail
  }
}

let csrfToken = ''

export function setCsrfToken(token: string) {
  csrfToken = token
}

const FIELD_LABELS: Record<string, string> = {
  email: 'Email',
  password: 'Password', // pragma: allowlist secret (a field label)
  handle: 'Handle',
  role_title: 'Role title',
  company_name: 'Company',
  job_url: 'Job link',
  stage: 'Stage',
  deadline: 'Deadline',
  applied_on: 'Applied on',
  salary_note: 'Salary note',
  notes: 'Notes',
  title: 'Role title',
  location: 'Location',
  ad_text: 'Ad text',
  agency_name: 'Agency name',
  url: 'Job link',
  text: 'Ad text',
  company: 'Company',
  agency: 'Agency name',
  reason: 'Reason',
  note: 'Note',
  tags: 'Tags',
  invite_code: 'Invite code',
  ideal_role: 'Ideal role',
  weekly_target: 'Weekly target',
}

/** A message people can read, and the field it's about. */
// The validator's wording ("String should have at least 1 character") in
// plain words, for the mistakes a person can make in a form. Anything else
// (only API callers can cause it) is shown as it is.
function plainMessage(msg: string): string {
  if (msg === 'Field required' || /^String should have at least 1 character$/.test(msg)) return 'please fill this in.'
  const short = /^String should have at least (\d+) characters$/.exec(msg)
  if (short) return `please use at least ${short[1]} characters.`
  const long = /^String should have at most (\d+) characters$/.exec(msg)
  if (long) return `please keep it to ${long[1]} characters or fewer.`
  if (msg.startsWith('value is not a valid email address')) return 'please enter a full email address, like name@example.com.'
  return msg
}

export function describe(detail: unknown, fallback: string): { message: string; field?: string } {
  if (typeof detail === 'string') return { message: detail }
  // FastAPI validation errors: [{loc, msg}, ...]
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: unknown; loc?: unknown }
    if (typeof first.msg === 'string') {
      const key = Array.isArray(first.loc) ? String(first.loc[first.loc.length - 1]) : ''
      const field = key && key !== 'body' ? key : undefined
      // Our own validators write whole sentences; show them as they are.
      if (first.msg.startsWith('Value error, ')) return { message: first.msg.slice('Value error, '.length), field }
      const label = field ? (FIELD_LABELS[field] ?? field.replace(/_/g, ' ')) : ''
      const plain = plainMessage(first.msg)
      return { message: label ? `${label}: ${plain}` : plain, field }
    }
  }
  return { message: fallback }
}

async function send(method: string, path: string, accept: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = { Accept: accept }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken
  const response = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch((cause: unknown) => {
    // The browser's own words are for developers, and each browser has others.
    throw new Error("The server didn't answer. Check your connection, then try again.", { cause })
  })
  if (!response.ok) {
    let message =
      response.status === 429
        ? 'Too many attempts. Please wait a minute.'
        : 'Something went wrong. Please try again.'
    let field: string | undefined
    let detail: unknown
    try {
      const data = (await response.json()) as { detail?: unknown }
      detail = data.detail
      ;({ message, field } = describe(detail, message))
    } catch {
      // keep the generic message
    }
    throw new ApiError(response.status, message, field, detail)
  }
  return response
}

export async function request<T>(
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  body?: unknown,
): Promise<T> {
  const response = await send(method, path, 'application/json', body)
  if (response.status === 204) return undefined as T
  try {
    return (await response.json()) as T
  } catch {
    // e.g. a proxy's HTML page while the service is waking up
    throw new ApiError(response.status, 'The server sent an unexpected reply. Please try again.')
  }
}

const found = (role: BoardRole, result: CheckResult) => role.checks.filter((c) => c.result === result).map((c) => c.id)

export const getJson = <T>(path: string) => request<T>('GET', path)

export const api = {
  meta: () => getJson<Meta>('/api/meta'),
  me: () => getJson<Me>('/api/auth/me'),
  signup: (email: string, password: string, invite_code = '') =>
    request<{ detail: string }>('POST', '/api/auth/signup', { email, password, ...(invite_code && { invite_code }) }),
  login: (email: string, password: string) =>
    request<{ detail: string }>('POST', '/api/auth/login', { email, password }),
  logout: () => request<void>('POST', '/api/auth/logout'),
  verifyEmail: (token: string) =>
    request<{ detail: string }>('POST', '/api/auth/verify-email', { token }),
  resendVerification: () => request<{ detail: string }>('POST', '/api/auth/resend-verification'),
  requestReset: (email: string) =>
    request<{ detail: string }>('POST', '/api/auth/password-reset/request', { email }),
  confirmReset: (token: string, password: string) =>
    request<{ detail: string }>('POST', '/api/auth/password-reset/confirm', { token, password }),

  listApplications: (params: URLSearchParams) =>
    getJson<ApplicationPage>(`/api/applications?${params.toString()}`),
  getApplication: (id: string) =>
    getJson<ApplicationDetail>(`/api/applications/${encodeURIComponent(id)}`),
  createApplication: (input: ApplicationInput) =>
    request<ApplicationDetail>('POST', '/api/applications', input),
  updateApplication: (id: string, patch: Partial<ApplicationInput>) =>
    request<ApplicationDetail>('PATCH', `/api/applications/${encodeURIComponent(id)}`, patch),
  deleteApplication: (id: string) =>
    request<void>('DELETE', `/api/applications/${encodeURIComponent(id)}`),

  chooseHandle: (handle: string) => request<{ handle: string }>('PUT', '/api/account/handle', { handle }),
  updateSettings: (reminder_opt_in: boolean) =>
    request<{ reminder_opt_in: boolean }>('PATCH', '/api/account/settings', { reminder_opt_in }),
  digestPreview: () => getJson<DigestPreview>('/api/account/digest-preview'),
  deleteAccount: (confirm_handle: string, remove_posts = false) =>
    request<void>('DELETE', '/api/account', { confirm_handle, remove_posts }),

  listBoard: (params: URLSearchParams) => getJson<BoardPage>(`/api/board?${params.toString()}`),
  myPosts: (offset = 0) => getJson<BoardPage>(`/api/board/mine?offset=${offset}`),
  postRole: (input: BoardPostInput) => request<PostResult>('POST', '/api/board', input),
  deletePost: (id: string) => request<void>('DELETE', `/api/board/${encodeURIComponent(id)}`),
  saveRole: (id: string) =>
    request<ApplicationDetail>('POST', `/api/board/${encodeURIComponent(id)}/save`),
  reportRole: (id: string, about: ReportAbout, reason: ReportReason, note: string | null) =>
    request<{ detail: string }>('POST', `/api/board/${encodeURIComponent(id)}/report`, { about, reason, note }),
  checkJob: (input: CheckInput) => request<CheckerResult>('POST', '/api/check', input),

  dira: () => getJson<DiraOverview>('/api/dira'),
  updateDiraSettings: (checkin_interval_weeks: CheckinInterval | null, weekly_target: number | null) =>
    request<DiraSettings>('PATCH', '/api/dira/settings', { checkin_interval_weeks, weekly_target }),
  checkinPrompt: () => getJson<CheckinPrompt>('/api/dira/checkin'),
  saveCheckin: (input: CheckinInput) => request<Checkin>('POST', '/api/dira/checkins', input),
  deleteCheckin: (id: string) => request<void>('DELETE', `/api/dira/checkins/${encodeURIComponent(id)}`),
  patterns: () => getJson<Patterns>('/api/dira/patterns'),
  entries: (params: URLSearchParams) => getJson<Entry[]>(`/api/dira/entries?${params.toString()}`),
  addEntry: (kind: EntryKind, text: string, application_id: string | null = null, happened_on: string | null = null) =>
    request<Entry>('POST', '/api/dira/entries', { kind, text, application_id, happened_on }),
  updateEntry: (id: string, patch: { text?: string; done?: boolean }) =>
    request<Entry>('PATCH', `/api/dira/entries/${encodeURIComponent(id)}`, patch),
  deleteEntry: (id: string) => request<void>('DELETE', `/api/dira/entries/${encodeURIComponent(id)}`),

  diraMap: () => getJson<MapOverview>('/api/dira/map'),
  mapSeed: () => getJson<MapContents>('/api/dira/map/seed'),
  saveMap: (map: MapContents, version: number, accepted: string[]) =>
    request<MapContents & { version: number }>('PUT', '/api/dira/map', { ...map, version, accepted }),
  deleteMap: () => request<void>('DELETE', '/api/dira/map'),
  mapSnapshot: (id: string) => getJson<MapContents>(`/api/dira/map/snapshots/${encodeURIComponent(id)}`),
  deleteSnapshot: (id: string) => request<void>('DELETE', `/api/dira/map/snapshots/${encodeURIComponent(id)}`),
  dismissSuggestion: (id: string) =>
    request<void>('POST', `/api/dira/map/suggestions/${encodeURIComponent(id)}/dismiss`),

  contextPack: async (applicationId?: string) => {
    const query = applicationId ? `?application_id=${encodeURIComponent(applicationId)}` : ''
    const response = await send('GET', `/api/context-pack${query}`, 'text/markdown')
    return response.text()
  },
  consentRequest: (params: ConsentParams) => request<ConsentInfo>('POST', '/api/oauth/request', params),
  consentDecision: (input: ConsentParams & { approve: boolean; scopes: Scope[] }) =>
    request<{ return_to: string }>('POST', '/api/oauth/decision', input),
  connections: () => getJson<ConnectedApp[]>('/api/connections'),
  disconnect: (id: string) => request<void>('DELETE', `/api/connections/${encodeURIComponent(id)}`),

  boardRole: (id: string) => getJson<BoardRole>(`/api/board/${encodeURIComponent(id)}`),
  editRole: (id: string, role: BoardPostInput, before: RoleInput) =>
    request<{ role: AdminRole; message: string }>('PATCH', `/api/admin/board/${encodeURIComponent(id)}`, { ...role, before }),
  confirmRole: (role: BoardRole, reason: string) =>
    request<AdminRole>('POST', `/api/admin/board/${encodeURIComponent(role.id)}/confirm`, {
      reason,
      job_url: role.job_url,
      company_name: role.company_name,
      flags: found(role, 'flag'),
      warnings: found(role, 'warn'),
    }),
  takeBackConfirmation: (id: string) => request<AdminRole>('DELETE', `/api/admin/board/${encodeURIComponent(id)}/confirm`),
  companyDone: (company_key: string, seen_until: string) =>
    request<void>('POST', '/api/admin/companies/done', { company_key, seen_until }),
  moderationQueue: () => getJson<ModerationQueue>('/api/admin/queue'),
  moderate: (id: string, action: 'approve' | 'hide' | 'restore') =>
    request<AdminRole>('POST', `/api/admin/board/${encodeURIComponent(id)}/${action}`),
  invites: () => getJson<Invites>('/api/admin/invites'),
  createInvite: (uses: number, days: number) =>
    request<Invite & { code: string }>('POST', '/api/admin/invites', { uses, days }),
  revokeInvite: (id: string) => request<Invite>('POST', `/api/admin/invites/${encodeURIComponent(id)}/revoke`),
  dailyCounts: () => getJson<DailyCount[]>('/api/admin/counts'),
  neaStatus: () => getJson<NeaStatus>('/api/admin/nea'),
  uploadNea: (csv: string, upload: string, part: number, parts: number) =>
    request<NeaStatus>('POST', '/api/admin/nea', { csv, upload, part, parts }),
}

/** Every page of a list, 50 at a time (the API's cap). */
export async function listAll(params: URLSearchParams, maxPages = 40): Promise<Application[]> {
  const items: Application[] = []
  let offset: number | null = 0
  for (let page = 0; offset !== null && page < maxPages; page++) {
    params.set('offset', String(offset))
    const result: ApplicationPage = await api.listApplications(params)
    items.push(...result.items)
    offset = result.next_offset
  }
  return items
}
