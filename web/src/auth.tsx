import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, ApiError, setCsrfToken, type Me } from './api'
import { AuthContext } from './auth-context'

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

  const refresh = useCallback(async () => {
    const current = await fetchMe()
    // A hiccup (waking up, no signal) signs nobody out.
    if (current !== undefined) setMe(current)
    setFailed(current === undefined)
    setLoading(false)
    return current ?? null
  }, [])

  const forget = useCallback(() => {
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
      setMe(current ?? null)
      setFailed(current === undefined)
      setLoading(false)
    })
    return () => {
      active = false
    }
  }, [])

  const unsure = failed && me === null
  const value = useMemo(
    () => ({ me, loading, unsure, refresh, logout, forget }),
    [me, loading, unsure, refresh, logout, forget],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
