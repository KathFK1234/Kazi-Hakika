import { api, type AdminRole, type BoardRole } from './api'
import { askFirst } from './askFirst'

/** Takes a role off the board, after asking. Null when the answer was no. */
export async function withdraw(role: BoardRole): Promise<AdminRole | null> {
  const sure = await askFirst({
    title: 'Withdraw this role?',
    text: `"${role.title}" goes from the board, and whoever shared it sees in My posts that a moderator withdrew it. You can put it back on the Moderation page.`,
    yes: 'Withdraw',
  })
  return sure ? api.moderate(role.id, 'hide') : null
}
