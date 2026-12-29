/** The fields of a role on the board that a message can be about. */
export const ROLE_FIELDS = ['title', 'company_name', 'job_url', 'location', 'deadline'] as const

export const orNull = (v: string) => (v.trim() === '' ? null : v)
