import { createContext, useContext } from 'react'
import type { User } from './accounts'

export type Session = {
  user: User
  isAdmin: boolean
  logout: () => Promise<void>
  /** Replace the signed-in account after it changed (e.g. a new name). */
  updateUser: (user: User) => void
}

export const SessionContext = createContext<Session | null>(null)

/** The signed-in account. Only usable below `<SessionGate>`. */
export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) throw new Error('useSession must be used inside <SessionGate>.')
  return session
}
