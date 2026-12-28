import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, ApiError, setCsrfToken, type Me } from './api'
import { AuthContext } from './auth-context'
import { onTabWord, tellTabs } from './tabs'

/** Who is signed in; null if nobody; undefined if the server couldn't say. */
async function fetchMe(): Promise<Me | null | undefined> {
  try {
    const current = await api.me()
    setCsrfToken(current.csrf_token)
    return current
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) return undefined
    setCsrfToken('')
    return null
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  const [failed, setFailed] = useState(false)

  // The sign-in this tab knows of: a new one has another token.
  const known = useRef('')

  const look = useCallback(async (tell: boolean) => {
    const current = await fetchMe()
    if (current !== undefined) {
      const token = current?.csrf_token ?? ''
      if (tell && token !== known.current) tellTabs(token ? 'changed' : 'ended')
      known.current = token
    }
    // A hiccup (waking up, no signal) signs nobody out.
    if (current !== undefined) setMe(current)
    setFailed(current === undefined)
    setLoading(false)
    return current ?? null
  }, [])
  const refresh = useCallback(() => look(true), [look])

  const forget = useCallback(() => {
    if (known.current) tellTabs('ended')
    known.current = ''
    setCsrfToken('')
    setMe(null)
    setFailed(false)
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.logout()
    } catch (error) {
      // Only the server can end the session: until it has, they're signed in,
      // and on a shared computer they need to know.
      const status = error instanceof ApiError ? error.status : 0
      // 403: they signed in again in another tab, so our token is the old one.
      if (status === 403 && (await fetchMe())) await api.logout()
      else if (status !== 401 && status !== 403) throw error
    }
    forget()
  }, [forget])

  useEffect(() => {
    let active = true
    fetchMe().then((current) => {
      if (!active) return
      known.current = current?.csrf_token ?? ''
      setMe(current ?? null)
      setFailed(current === undefined)
      setLoading(false)
    })
    return () => {
      active = false
    }
  }, [])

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
