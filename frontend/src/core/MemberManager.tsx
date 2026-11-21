import { useEffect, useState } from 'react'
import { ArrowRight, Copy, Plus, RotateCcw, UserPlus, UsersRound, XCircle } from 'lucide-react'
import { accountsApi, initial, roleLabel, type Invitation, type Member } from './accounts'
import { messageFrom } from './api'
import { formatDate } from './format'
import { Loading } from './ui'
import './MemberManager.css'

function invitationStatus(invitation: Invitation) {
  if (invitation.redeemed_at) return 'Utilisée'
  if (invitation.revoked_at) return 'Révoquée'
  if (new Date(invitation.expires_at) <= new Date()) return 'Expirée'
  return 'En attente'
}

/** Admin view of the place's accounts and invitations (shared by every app). */
export function MemberManager() {
  const [members, setMembers] = useState<Member[]>([])
  const [invitations, setInvitations] = useState<Invitation[]>([])
  const [created, setCreated] = useState<{ id: string; token: string; url: string } | null>(null)
  const [inviteEmail, setInviteEmail] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const reload = () => setVersion((value) => value + 1)

  useEffect(() => {
    let current = true
    Promise.all([accountsApi.members(), accountsApi.invitations()])
      .then(([nextMembers, nextInvitations]) => {
        if (!current) return
        setMembers(nextMembers)
        setInvitations(nextInvitations)
      })
      .catch((loadError: unknown) => { if (current) setError(messageFrom(loadError)) })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [version])

  /** Runs an admin action with shared busy/error/notice handling. */
  async function run(action: () => Promise<string>) {
    setError('')
    setNotice('')
    setBusy(true)
    try {
      setNotice(await action())
    } catch (actionError) {
      setError(messageFrom(actionError))
    } finally {
      setBusy(false)
    }
  }

  const createInvite = () => run(async () => {
    const invitation = await accountsApi.createInvitation()
    const url = new URL(window.location.href)
    url.search = ''
    url.searchParams.set('invite', invitation.token)
    setCreated({ id: invitation.id, token: invitation.token, url: url.toString() })
    setInviteEmail('')
    reload()
    return 'Invitation créée. Copiez le lien ou envoyez-le par e-mail avant de quitter cette page.'
  })

  async function copyInvite() {
    if (!created) return
    setError('')
    try {
      await navigator.clipboard.writeText(created.url)
      setNotice('Lien copié dans le presse-papiers.')
    } catch (copyError) {
      setError(`Copie automatique impossible : ${messageFrom(copyError)} Sélectionnez le lien pour le copier manuellement.`)
    }
  }

  const emailInvite = () => run(async () => {
    if (!created) return ''
    await accountsApi.emailInvitation(created.id, inviteEmail.trim(), created.token)
    return 'Invitation envoyée par e-mail.'
  })

  function revokeInvite(invitation: Invitation) {
    if (!window.confirm('Révoquer cette invitation ?')) return
    void run(async () => {
      await accountsApi.revokeInvitation(invitation.id)
      reload()
      return 'Invitation révoquée.'
    })
  }

  function setMemberActive(member: Member, active: boolean) {
    if (!window.confirm(`Voulez-vous ${active ? 'réactiver' : 'désactiver'} le compte de ${member.name} ?`)) return
    void run(async () => {
      await accountsApi.setMemberActive(member.id, active)
      reload()
      return active ? 'Compte réactivé. Le membre devra se reconnecter.' : 'Compte désactivé. Les réservations sont conservées.'
    })
  }

  return (
    <div className="member-settings">
      <section className="member-section">
        <div className="settings-intro">
          <div className="settings-icon"><UsersRound size={19} /></div>
          <div><h3>Les membres</h3><p>Gérez l’accès au lieu sans supprimer l’historique des réservations.</p></div>
        </div>
        {loading ? <Loading label="Chargement des membres…" /> : (
          <div className="member-list">
            {members.map((member) => (
              <div className={`member-row ${member.active ? '' : 'member-inactive'}`} key={member.id}>
                <span className="member-avatar">{initial(member.name)}</span>
                <span className="member-details"><strong>{member.name}</strong><small>{member.email}</small></span>
                <span className={`member-role ${member.role}`}>{roleLabel(member.role)}</span>
                <span className={`member-state ${member.active ? 'active' : 'inactive'}`}>{member.active ? 'Actif' : 'Désactivé'}</span>
                {member.role === 'member' && (
                  <button
                    className={`button ${member.active ? 'button-outline-danger' : 'button-quiet'}`}
                    disabled={busy}
                    onClick={() => setMemberActive(member, !member.active)}
                    type="button"
                  >
                    {member.active ? 'Désactiver' : <><RotateCcw size={14} /> Réactiver</>}
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="member-section">
        <div className="settings-intro">
          <div className="settings-icon"><UserPlus size={19} /></div>
          <div><h3>Inviter un membre</h3><p>Les liens sont à usage unique et expirent après 7 jours.</p></div>
        </div>
        <button className="button button-primary" disabled={busy} onClick={() => void createInvite()} type="button">
          <Plus size={15} /> Créer une invitation
        </button>
        {created && (
          <div className="invite-link-box">
            <label htmlFor="invite-link">Lien d’invitation · affiché uniquement ici</label>
            <div>
              <input id="invite-link" readOnly value={created.url} />
              <button className="button button-quiet" onClick={() => void copyInvite()} type="button"><Copy size={14} /> Copier</button>
            </div>
            <label htmlFor="invite-email">Envoyer aussi à une adresse e-mail</label>
            <div>
              <input autoComplete="email" id="invite-email" onChange={(event) => setInviteEmail(event.target.value)} placeholder="nom@organisation.fr" type="email" value={inviteEmail} />
              <button className="button button-quiet" disabled={busy || !inviteEmail.trim()} onClick={() => void emailInvite()} type="button"><ArrowRight size={14} /> Envoyer</button>
            </div>
          </div>
        )}
        {invitations.length > 0 && (
          <div className="invitation-list">
            {invitations.map((invitation) => {
              const status = invitationStatus(invitation)
              return (
                <div className="invitation-row" key={invitation.id}>
                  <span><strong>{status}</strong><small>Expire le {formatDate(new Date(invitation.expires_at), { day: 'numeric', month: 'short', year: 'numeric' })}</small></span>
                  {status === 'En attente' && (
                    <button className="icon-button icon-danger" disabled={busy} onClick={() => revokeInvite(invitation)} aria-label="Révoquer l’invitation" type="button"><XCircle size={16} /></button>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </section>
      {notice && <p className="member-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  )
}
