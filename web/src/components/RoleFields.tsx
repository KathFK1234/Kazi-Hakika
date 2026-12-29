import type { RoleInput } from '../api'
import { fieldError, type Problem } from '../errors'
import { orNull } from '../roleFields'
import { Field } from './Field'

type Props = {
  form: RoleInput
  onChange: (change: Partial<RoleInput>) => void
  problem: Problem | null
}

/** What a role on the board says: the same fields to share one and to edit one. */
export function RoleFields({ form, onChange, problem }: Props) {
  return (
    <>
      <Field label="Role title" name="title" required maxLength={200} error={fieldError(problem, 'title')} value={form.title} onChange={(e) => onChange({ title: e.target.value })} />
      <Field label="Company" name="company_name" required maxLength={200} error={fieldError(problem, 'company_name')} value={form.company_name} onChange={(e) => onChange({ company_name: e.target.value })} />
      <Field
        label="Link to the job ad"
        name="job_url"
        type="url"
        inputMode="url"
        placeholder="https://"
        required
        maxLength={2048}
        hint="The company's own careers page or job site is best. Every post needs a link."
        error={fieldError(problem, 'job_url')}
        value={form.job_url}
        onChange={(e) => onChange({ job_url: e.target.value })}
      />
      <div className="field-row">
        <Field label="Location (optional)" name="location" maxLength={100} placeholder="e.g. Nairobi" error={fieldError(problem, 'location')} value={form.location ?? ''} onChange={(e) => onChange({ location: orNull(e.target.value) })} />
        <Field label="Deadline (optional)" name="deadline" type="date" error={fieldError(problem, 'deadline')} value={form.deadline ?? ''} onChange={(e) => onChange({ deadline: orNull(e.target.value) })} />
      </div>
      <label className="check">
        <input type="checkbox" checked={form.remote} onChange={(e) => onChange({ remote: e.target.checked })} />
        Remote role
      </label>
    </>
  )
}
