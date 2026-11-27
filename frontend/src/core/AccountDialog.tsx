import { useState, type FormEvent } from 'react'
import { KeyRound, LogOut, UserRound } from 'lucide-react'
import { accountsApi, roleLabel } from './accounts'
import { messageFrom } from './api'
import { useSession } from './session'
import { CloseButton, Modal } from './ui'
import './AccountDialog.css'

/** The signed-in person's own account: name, password, sign-out. */
export function AccountDialog({ onClose, onSignOut }: { onClose: () => void; onSignOut: () => void }) {
  const { user, updateUser } = useSession()
  const [name, setName] = useState(user.name)
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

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

  function saveName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      updateUser(await accountsApi.updateProfile(name))
      return 'Nom enregistré.'
    })
  }

  function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (newPassword !== confirmation) {
      setNotice('')
      setError('Les deux nouveaux mots de passe ne correspondent pas.')
      return
    }
    void run(async () => {
      await accountsApi.changePassword(currentPassword, newPassword)
      setCurrentPassword('')
      setNewPassword('')
      setConfirmation('')
      return 'Mot de passe modifié. Vos autres appareils ont été déconnectés.'
    })
  }

  return (
    <Modal className="account-modal" labelledBy="account-title" onClose={onClose}>
      <div className="modal-top">
        <div>
          <span className="eyebrow">MON COMPTE</span>
          <h2 id="account-title">{user.name}</h2>
          <p className="account-meta">{user.email} · {roleLabel(user.role)}</p>
        </div>
        <CloseButton onClick={onClose} />
      </div>

      <form className="form-stack account-section" onSubmit={saveName}>
        <h3><UserRound size={15} /> Nom affiché</h3>
        <label>Prénom et nom
          <input autoComplete="name" maxLength={80} minLength={2} onChange={(event) => setName(event.target.value)} required value={name} />
        </label>
        <div className="modal-actions">
          <button className="button button-quiet" disabled={busy || name.trim() === user.name} type="submit">Enregistrer</button>
        </div>
      </form>

      <form className="form-stack account-section" onSubmit={savePassword}>
        <h3><KeyRound size={15} /> Mot de passe</h3>
        {/* Lets password managers attach the new password to the right account. */}
        <input autoComplete="username" hidden readOnly value={user.email} />
        <label>Mot de passe actuel
          <input autoComplete="current-password" onChange={(event) => setCurrentPassword(event.target.value)} required type="password" value={currentPassword} />
        </label>
        <div className="form-row">
          <label>Nouveau mot de passe
            <input autoComplete="new-password" minLength={10} onChange={(event) => setNewPassword(event.target.value)} required type="password" value={newPassword} />
          </label>
          <label>Confirmation
            <input autoComplete="new-password" minLength={10} onChange={(event) => setConfirmation(event.target.value)} required type="password" value={confirmation} />
          </label>
        </div>
        <span className="field-hint">10 caractères minimum</span>
        <div className="modal-actions">
          <button className="button button-quiet" disabled={busy} type="submit">Changer le mot de passe</button>
        </div>
      </form>

      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="account-notice" role="status">{notice}</p>}

      <div className="account-footer">
        <button className="button button-outline-danger" onClick={onSignOut} type="button"><LogOut size={14} /> Se déconnecter</button>
      </div>
    </Modal>
  )
}
