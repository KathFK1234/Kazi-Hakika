import { useEffect, useRef } from 'react'
import { useAuth } from '../auth-context'
import { forgetOthers, leaveAi } from './liveAi'

/** Once someone signs out, or someone else signs in, their AI account and what
 *  they said in the chats go. Only while a chat can read the tracker. */
export function useLeaveAi(on: boolean): void {
  const { me, loading, unsure } = useAuth()
  const id = me?.id
  const known = !loading && !unsure
  const before = useRef(id)
  useEffect(() => {
    if (!known) return
    const was = before.current
    before.current = id
    if (!on) return
    if (was !== undefined && was !== id) void leaveAi(was)
    else forgetOthers(id)
  }, [on, known, id])
}
