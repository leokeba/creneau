import { useState, type FormEvent } from 'react'
import { ArrowRight, CalendarDays, ShieldCheck, Sparkles } from 'lucide-react'
import { accountsApi, type User } from './accounts'
import { messageFrom } from './api'
import './AuthScreen.css'

type Mode = 'login' | 'register' | 'forgot' | 'reset'

const COPY: Record<Mode, { submit: string }> = {
  login: { submit: 'Se connecter' },
  register: { submit: 'Créer mon compte' },
  forgot: { submit: 'Envoyer le lien' },
  reset: { submit: 'Enregistrer et se connecter' },
}

function clearLinkToken() {
  window.history.replaceState(null, '', window.location.pathname)
}

export function AuthScreen({
  hasUsers,
  initialError = '',
  onAuthenticated,
}: {
  hasUsers: boolean
  initialError?: string
  onAuthenticated: (user: User) => void
}) {
  const [params] = useState(() => new URLSearchParams(window.location.search))
  const inviteToken = params.get('invite') ?? ''
  const [resetToken, setResetToken] = useState(() => params.get('reset') ?? '')
  const [mode, setMode] = useState<Mode>(resetToken ? 'reset' : inviteToken || !hasUsers ? 'register' : 'login')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState(initialError)
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(false)

  function switchTo(next: Mode) {
    setError('')
    setNotice('')
    setPassword('')
    setConfirmation('')
    if (mode === 'reset') {
      setResetToken('')
      clearLinkToken()
    }
    setMode(next)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setNotice('')
    if (mode === 'reset' && password !== confirmation) {
      setError('Les deux mots de passe ne correspondent pas.')
      return
    }
    setLoading(true)
    try {
      if (mode === 'forgot') {
        await accountsApi.requestPasswordReset(email)
        setNotice('Si un compte actif correspond à cette adresse, un lien valable une heure vient de lui être envoyé.')
        return
      }
      const result = mode === 'register'
        ? await accountsApi.register({ name, email, password, ...(inviteToken ? { invite_token: inviteToken } : {}) })
        : mode === 'reset'
          ? await accountsApi.confirmPasswordReset(resetToken, password)
          : await accountsApi.login({ email, password })
      if (inviteToken || resetToken) clearLinkToken()
      onAuthenticated(result.user)
    } catch (submitError) {
      setError(messageFrom(submitError))
    } finally {
      setLoading(false)
    }
  }

  const registering = mode === 'register'
  const choosingPassword = registering || mode === 'reset'
  const heading = {
    login: 'Heureux de vous revoir.',
    register: inviteToken ? 'Vous êtes invité au lieu.' : 'Bienvenue au lieu.',
    forgot: 'Mot de passe oublié ?',
    reset: 'Choisissez un nouveau mot de passe.',
  }[mode]
  const intro = {
    login: 'Connectez-vous pour retrouver l’agenda partagé.',
    register: inviteToken ? 'Créez votre compte pour rejoindre l’agenda partagé.' : 'L’agenda partagé pour faire vivre les espaces ensemble.',
    forgot: 'Indiquez votre adresse e-mail : nous vous enverrons un lien pour en choisir un nouveau.',
    reset: 'Il remplacera l’ancien, et vos autres appareils seront déconnectés.',
  }[mode]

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
          {mode !== 'reset' && (
            <label>
              Adresse e-mail
              <input autoComplete="email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
            </label>
          )}
          {mode !== 'forgot' && (
            <label>
              {mode === 'reset' ? 'Nouveau mot de passe' : 'Mot de passe'}
              <input
                autoComplete={choosingPassword ? 'new-password' : 'current-password'}
                minLength={choosingPassword ? 10 : 1}
                onChange={(event) => setPassword(event.target.value)}
                required
                type="password"
                value={password}
              />
              {choosingPassword && <span className="field-hint">10 caractères minimum</span>}
            </label>
          )}
          {mode === 'reset' && (
            <label>
              Confirmez le mot de passe
              <input autoComplete="new-password" minLength={10} onChange={(event) => setConfirmation(event.target.value)} required type="password" value={confirmation} />
            </label>
          )}
          {error && <p className="form-error" role="alert">{error}</p>}
          {notice && <p className="auth-notice" role="status">{notice}</p>}
          <button className="button button-primary button-wide" disabled={loading} type="submit">
            {loading ? 'Un instant…' : COPY[mode].submit}
            <ArrowRight size={16} />
          </button>
        </form>
        {mode === 'login' && (
          <p className="auth-switch">
            Mot de passe oublié ?
            <button type="button" onClick={() => switchTo('forgot')}>Recevoir un lien</button>
          </p>
        )}
        {(mode === 'forgot' || mode === 'reset') && (
          <p className="auth-switch">
            <button type="button" onClick={() => switchTo('login')}>Retour à la connexion</button>
          </p>
        )}
        {(mode === 'login' || registering) && (!hasUsers || inviteToken) && (
          <p className="auth-switch">
            {registering ? 'Vous avez déjà un compte ?' : 'Vous découvrez le lieu ?'}
            <button type="button" onClick={() => switchTo(registering ? 'login' : 'register')}>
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
