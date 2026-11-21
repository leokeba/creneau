import { Check, SlidersHorizontal, UserRound, X } from 'lucide-react'
import { EmptyState } from '../../core/ui'
import { overlaps } from './calendar/model'
import { formatDate, timeRange } from './date'
import { StatusTag } from './StatusTag'
import type { Reservation } from './types'
import './RequestBoard.css'

export function RequestBoard({
  requests,
  activeAround,
  onSelect,
  onApprove,
  onReject,
}: {
  requests: Reservation[]
  /** Active reservations over the period the requests span, to show overlaps. */
  activeAround: Reservation[]
  onSelect: (reservation: Reservation) => void
  onApprove: (reservation: Reservation) => void
  onReject: (reservation: Reservation) => void
}) {
  if (requests.length === 0) {
    return <EmptyState title="Tout est à jour" text="Les nouvelles demandes apparaîtront ici." />
  }
  return (
    <div className="request-list">
      {requests.map((reservation) => {
        const conflicts = activeAround.filter((other) => overlaps(reservation, other))
        const start = new Date(reservation.starts_at)
        return (
          <article className="request-card" key={reservation.id}>
            <div className="request-card-main">
              <div className="request-card-date">
                <strong>{formatDate(start, { day: '2-digit' })}</strong>
                <span>{formatDate(start, { month: 'short' })}</span>
              </div>
              <div className="request-card-content">
                <div className="request-card-title-line">
                  <h3>{reservation.title}</h3>
                  <StatusTag status={reservation.status} />
                </div>
                <p>{reservation.space_name} <span>·</span> {timeRange(reservation.starts_at, reservation.ends_at)}</p>
                <p className="request-organizer"><UserRound size={14} /> Demande de {reservation.organizer}</p>
                {reservation.description && <p className="request-description">{reservation.description}</p>}
                {conflicts.length > 0 && (
                  <div className="conflict-alert"><SlidersHorizontal size={15} /> Chevauche {conflicts.map((item) => item.title).join(', ')} dans cette salle.</div>
                )}
              </div>
            </div>
            <div className="request-actions">
              <button className="button button-quiet" onClick={() => onSelect(reservation)} type="button">Détails</button>
              <button className="button button-outline-danger" onClick={() => onReject(reservation)} type="button"><X size={15} /> Refuser</button>
              <button className="button button-primary" onClick={() => onApprove(reservation)} type="button"><Check size={15} /> Accepter</button>
            </div>
          </article>
        )
      })}
    </div>
  )
}
