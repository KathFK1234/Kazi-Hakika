import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, ApiError, setCsrfToken, type Me } from './api'
import { AuthContext } from './auth-context'
import { onTabWord, tellTabs } from './tabs'

/** Who is signed in; null if nobody; undefined if the server couldn't say. */
async function fetchMe(): Promise<Me | null | undefined> {
  try {
    return await api.me()
  } catch (error) {
    return error instanceof ApiError && error.status === 401 ? null : undefined
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)

  // The sign-in this tab knows of: a new one has another token.
  const known = useRef('')
  // Answers can overtake each other, and a sign-out too: one older than what is
  // known would bring back someone who has left.
  const order = useRef({ last: 0, known: 0 })
  const latest = useRef<Me | null>(null)

  const heard = useCallback((mine: number, current: Me | null | undefined, tell: boolean) => {
    if (mine < order.current.known) return latest.current
    // A hiccup (waking up, no signal) signs nobody out.
    if (current !== undefined) {
      order.current.known = mine
      const token = current?.csrf_token ?? ''
      if (tell && token !== known.current) tellTabs(token ? 'changed' : 'ended')
      known.current = token
      latest.current = current
      setCsrfToken(token)
      setMe(current)
    }
    setFailed(current === undefined)
    setLoading(false)
    return current ?? null
  }, [])
  const look = useCallback(
    async (tell: boolean) => {
      const mine = (order.current.last += 1)
      return heard(mine, await fetchMe(), tell)
    },
    [heard],
  )
  const refresh = useCallback(() => look(true), [look])

  const forget = useCallback(() => {
    if (known.current) tellTabs('ended')
    known.current = ''
    latest.current = null
    order.current.known = order.current.last += 1
    setCsrfToken('')
    setMe(null)
    setFailed(false)
    setLoading(false)
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.logout()
    } catch (error) {
      // Only the server can end the session: until it has, they're signed in,
      // and on a shared computer they need to know.
      const status = error instanceof ApiError ? error.status : 0
      // 403: they signed in again in another tab, so our token is the old one.
      const again = status === 403 ? await fetchMe() : null
      if (again) {
        setCsrfToken(again.csrf_token)
        await api.logout()
      } else if (status !== 401 && status !== 403) throw error
    }
    forget()
  }, [forget])

  useEffect(() => {
    const mine = (order.current.last += 1)
    void fetchMe().then((current) => heard(mine, current, false))
  }, [heard])

  // At once when someone has left: their pages go before the server is asked.
  useEffect(
    () =>
      onTabWord((word) => {
        // Told by another tab, so not passed on.
        if (word === 'ended') {
          known.current = ''
          forget()
        } else void look(false)
      }),
    [forget, look],
  )

  const unsure = failed && me === null
  const value = useMemo(
    () => ({ me, loading, unsure, refresh, logout, forget }),
    [me, loading, unsure, refresh, logout, forget],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
