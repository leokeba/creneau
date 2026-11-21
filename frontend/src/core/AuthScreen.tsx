import { useState, type FormEvent } from 'react'
import { ArrowRight, CalendarDays, ShieldCheck, Sparkles } from 'lucide-react'
import { accountsApi, type User } from './accounts'
import { messageFrom } from './api'
import './AuthScreen.css'

type Mode = 'login' | 'register'

export function AuthScreen({
  hasUsers,
  initialError = '',
  onAuthenticated,
}: {
  hasUsers: boolean
  initialError?: string
  onAuthenticated: (user: User) => void
}) {
  const [inviteToken] = useState(() => new URLSearchParams(window.location.search).get('invite') ?? '')
  const [mode, setMode] = useState<Mode>(inviteToken || !hasUsers ? 'register' : 'login')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(initialError)
  const [loading, setLoading] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      const result = mode === 'register'
        ? await accountsApi.register({ name, email, password, ...(inviteToken ? { invite_token: inviteToken } : {}) })
        : await accountsApi.login({ email, password })
      if (inviteToken) window.history.replaceState(null, '', window.location.pathname)
      onAuthenticated(result.user)
    } catch (submitError) {
      setError(messageFrom(submitError))
    } finally {
      setLoading(false)
    }
  }

  const registering = mode === 'register'
  const heading = registering ? (inviteToken ? 'Vous êtes invité au lieu.' : 'Bienvenue au lieu.') : 'Heureux de vous revoir.'
  const intro = registering
    ? inviteToken ? 'Créez votre compte pour rejoindre l’agenda partagé.' : 'L’agenda partagé pour faire vivre les espaces ensemble.'
    : 'Connectez-vous pour retrouver l’agenda partagé.'

  return (
    <main className="auth-page">
      <div className="auth-brand"><span className="brand-mark"><CalendarDays size={20} /></span> créneau</div>
      <section className="auth-card">
        <div className="eyebrow"><Sparkles size={14} /> LE LIEU, EN COMMUN</div>
        <h1>{heading}</h1>
        <p className="auth-intro">{intro}</p>
        <form className="form-stack" onSubmit={submit}>
          {registering && (
            <label>
              Votre prénom et nom
              <input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} minLength={2} required />
            </label>
          )}
          <label>
            Adresse e-mail
            <input autoComplete="email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
          </label>
          <label>
            Mot de passe
            <input
              autoComplete={registering ? 'new-password' : 'current-password'}
              minLength={registering ? 10 : 1}
              onChange={(event) => setPassword(event.target.value)}
              required
              type="password"
              value={password}
            />
            {registering && <span className="field-hint">10 caractères minimum</span>}
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="button button-primary button-wide" disabled={loading} type="submit">
            {loading ? 'Un instant…' : registering ? 'Créer mon compte' : 'Se connecter'}
            <ArrowRight size={16} />
          </button>
        </form>
        {(!hasUsers || inviteToken) && (
          <p className="auth-switch">
            {registering ? 'Vous avez déjà un compte ?' : 'Vous découvrez le lieu ?'}
            <button type="button" onClick={() => { setError(''); setMode(registering ? 'login' : 'register') }}>
              {registering ? 'Se connecter' : 'Créer un compte'}
            </button>
          </p>
        )}
        {registering && !hasUsers && !inviteToken && (
          <div className="first-account-note"><ShieldCheck size={15} /> Le premier compte créé devient administrateur.</div>
        )}
      </section>
      <p className="auth-footer">Un lieu partagé, des idées en commun.</p>
    </main>
  )
}
