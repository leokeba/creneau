import { useState } from 'react'
import { CalendarDays, Check, Clock3, DoorOpen, UserRound, X } from 'lucide-react'
import { useSession } from '../../core/session'
import { CloseButton, Modal } from '../../core/ui'
import { formatDate, timeRange } from './date'
import { StatusTag } from './StatusTag'
import type { Reservation, Scope } from './types'
import './ReservationDetails.css'

export type DetailActions = {
  onEdit: () => void
  onApprove: (scope: Scope) => void
  onReject: (scope: Scope, reason: string) => void
  onCancel: (scope: Scope) => void
}

export function ReservationDetails({
  reservation,
  busy,
  onClose,
  actions,
}: {
  reservation: Reservation
  busy: boolean
  onClose: () => void
  actions: DetailActions
}) {
  const { user, isAdmin } = useSession()
  const [scope, setScope] = useState<Scope>('one')
  const [reason, setReason] = useState('')
  const pending = reservation.status === 'pending'
  const ownPending = pending && reservation.user_id === user.id
  const active = reservation.status !== 'cancelled'
  // Members change their own pending requests; admins any active booking.
  const canEdit = isAdmin ? active && reservation.status !== 'rejected' : ownPending

  return (
    <Modal className="detail-modal" labelledBy="detail-title" onClose={onClose}>
      <div className="detail-colorbar" style={{ backgroundColor: reservation.space_color }} />
      <div className="modal-top">
        <div><StatusTag status={reservation.status} /><h2 id="detail-title">{reservation.title}</h2></div>
        <CloseButton onClick={onClose} />
      </div>
      <div className="detail-meta">
        <div><CalendarDays size={17} /><span>{formatDate(new Date(reservation.starts_at), { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</span></div>
        <div><Clock3 size={17} /><span>{timeRange(reservation.starts_at, reservation.ends_at)}</span></div>
        <div><DoorOpen size={17} /><span>{reservation.space_name}</span></div>
        <div><UserRound size={17} /><span>Organisé par {reservation.organizer}</span></div>
      </div>
      {reservation.description && <p className="detail-description">{reservation.description}</p>}
      {reservation.rejection_reason && <p className="rejection-note"><strong>Motif du refus :</strong> {reservation.rejection_reason}</p>}
      {reservation.series_id && <p className="series-note"><CalendarDays size={15} /> Occurrence {reservation.occurrence_index + 1} d’une série{reservation.is_exception ? ' · modifiée' : ''}</p>}
      {pending && isAdmin && (
        <label className="detail-reason">Motif de refus <span className="optional">(facultatif)</span>
          <input maxLength={500} onChange={(event) => setReason(event.target.value)} placeholder="Précisez votre décision…" value={reason} />
        </label>
      )}
      {reservation.series_id && isAdmin && (
        <label className="scope-label">Pour les actions sur cette demande
          <select onChange={(event) => setScope(event.target.value as Scope)} value={scope}>
            <option value="one">Cette occurrence uniquement</option>
            <option value="following">Cette occurrence et les suivantes</option>
            <option value="series">Toute la série</option>
          </select>
        </label>
      )}
      <div className="detail-actions">
        {canEdit && <button className="button button-quiet" onClick={actions.onEdit} type="button">Modifier</button>}
        {isAdmin && pending && (
          <>
            <button className="button button-outline-danger" disabled={busy} onClick={() => actions.onReject(scope, reason)} type="button"><X size={15} /> Refuser</button>
            <button className="button button-primary" disabled={busy} onClick={() => actions.onApprove(scope)} type="button"><Check size={15} /> Accepter</button>
          </>
        )}
        {!isAdmin && ownPending && <button className="button button-outline-danger" disabled={busy} onClick={() => actions.onCancel('one')} type="button">Annuler la demande</button>}
        {isAdmin && active && <button className="button button-outline-danger" disabled={busy} onClick={() => actions.onCancel(scope)} type="button"><X size={15} /> Annuler</button>}
      </div>
    </Modal>
  )
}
