import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { CalendarDays } from 'lucide-react'
import { accountsApi, type User } from './accounts'
import { messageFrom } from './api'
import { AuthScreen } from './AuthScreen'
import { SessionContext, type Session } from './session'
import './AppShell.css'

/** Resolves the session once, then shows the sign-in screen or the app. */
export function SessionGate({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [hasUsers, setHasUsers] = useState(true)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    accountsApi
      .session()
      .then((session) => {
        setUser(session.user)
        setHasUsers(session.has_users)
      })
      .catch((sessionError: unknown) => setError(messageFrom(sessionError)))
      .finally(() => setReady(true))
  }, [])

  const logout = useCallback(async () => {
    await accountsApi.logout()
    setUser(null)
  }, [])

  const session = useMemo<Session | null>(
    () => (user ? { user, isAdmin: user.role === 'admin', logout, updateUser: setUser } : null),
    [user, logout],
  )

  if (!ready) {
    return (
      <div className="loading-screen">
        <span className="loading-mark"><CalendarDays size={19} /></span>
        <span>Créneau</span>
      </div>
    )
  }
  if (!session) {
    const authenticated = (account: User) => {
      setUser(account)
      // Someone just signed in, so the place has accounts: after a logout,
      // offer sign-in rather than first-account setup.
      setHasUsers(true)
    }
    return <AuthScreen hasUsers={hasUsers} initialError={error} onAuthenticated={authenticated} />
  }
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>
}
