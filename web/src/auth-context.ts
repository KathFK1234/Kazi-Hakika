import { createContext, useContext } from 'react'
import type { Me } from './api'

export type AuthState = {
  me: Me | null
  loading: boolean
  /** The server couldn't say who is signed in, and nobody was known to be. */
  unsure: boolean
  refresh: () => Promise<Me | null>
  logout: () => Promise<void>
  /** The server has ended the session: show nobody as signed in, without asking it. */
  forget: () => void
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
