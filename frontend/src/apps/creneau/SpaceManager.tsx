import { useState, type FormEvent } from 'react'
import { Check, DoorOpen, Plus, Settings2, X, XCircle } from 'lucide-react'
import { messageFrom } from '../../core/api'
import { creneauApi } from './api'
import type { Space, SpaceInput } from './types'
import './SpaceManager.css'

const EMPTY_SPACE: SpaceInput = { name: '', description: '', color: '#d68155' }

export function SpaceManager({ spaces, onChanged }: { spaces: Space[]; onChanged: () => void }) {
  const [draft, setDraft] = useState<SpaceInput>(EMPTY_SPACE)
  const [editing, setEditing] = useState<Space | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function run(action: () => Promise<unknown>) {
    setError('')
    setBusy(true)
    try {
      await action()
      onChanged()
      return true
    } catch (actionError) {
      setError(messageFrom(actionError))
      return false
    } finally {
      setBusy(false)
    }
  }

  async function addSpace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (await run(() => creneauApi.createSpace(draft))) setDraft(EMPTY_SPACE)
  }

  async function saveSpace(space: Space) {
    const { id, ...body } = space
    if (await run(() => creneauApi.updateSpace(id, body))) setEditing(null)
  }

  function removeSpace(space: Space) {
    if (window.confirm(`Supprimer « ${space.name} » ?`)) void run(() => creneauApi.deleteSpace(space.id))
  }

  return (
    <div className="space-settings">
      <div className="settings-intro">
        <div className="settings-icon"><DoorOpen size={19} /></div>
        <div><h3>Les espaces</h3><p>Ajoutez et gérez les salles disponibles à la réservation.</p></div>
      </div>
      <div className="space-list">
        {spaces.map((space) => (
          <div className="space-setting-row" key={space.id}>
            {editing?.id === space.id ? (
              <div className="space-edit-form">
                <input aria-label="Nom de l’espace" value={editing.name} onChange={(event) => setEditing({ ...editing, name: event.target.value })} />
                <input aria-label="Description" value={editing.description} onChange={(event) => setEditing({ ...editing, description: event.target.value })} />
                <input aria-label="Couleur" type="color" value={editing.color} onChange={(event) => setEditing({ ...editing, color: event.target.value })} />
                <button className="icon-button" aria-label="Enregistrer" disabled={busy} onClick={() => void saveSpace(editing)} type="button"><Check size={17} /></button>
                <button className="icon-button" aria-label="Annuler" onClick={() => setEditing(null)} type="button"><X size={17} /></button>
              </div>
            ) : (
              <>
                <span className="space-color-dot" style={{ backgroundColor: space.color }} />
                <span className="space-setting-name">{space.name}</span>
                <span className="space-setting-description">{space.description}</span>
                <button className="icon-button" onClick={() => setEditing(space)} aria-label={`Modifier ${space.name}`} type="button"><Settings2 size={16} /></button>
                <button className="icon-button icon-danger" onClick={() => removeSpace(space)} aria-label={`Supprimer ${space.name}`} type="button"><XCircle size={16} /></button>
              </>
            )}
          </div>
        ))}
      </div>
      <form className="add-space-form" onSubmit={addSpace}>
        <div className="add-space-heading"><Plus size={16} /><strong>Ajouter un espace</strong></div>
        <div className="add-space-fields">
          <label>Nom<input value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} minLength={2} required /></label>
          <label>Description<input value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></label>
          <label>Couleur<input type="color" value={draft.color} onChange={(event) => setDraft({ ...draft, color: event.target.value })} /></label>
          <button className="button button-primary" disabled={busy} type="submit">Ajouter</button>
        </div>
      </form>
      {error && <p className="form-error">{error}</p>}
    </div>
  )
}
