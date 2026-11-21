import { TriangleAlert } from 'lucide-react'
import { timeRange } from '../date'
import type { Reservation } from '../types'
import { conflictLabel, spaceColor } from './model'

export function ReservationCard({
  reservation,
  onClick,
  compact = false,
  conflicted = false,
}: {
  reservation: Reservation
  onClick: (reservation: Reservation) => void
  compact?: boolean
  conflicted?: boolean
}) {
  return (
    <button
      aria-label={conflictLabel(reservation, conflicted)}
      className={`reservation-card ${compact ? 'reservation-compact' : ''} ${conflicted ? 'is-conflicted' : ''} status-card-${reservation.status}`}
      style={spaceColor(reservation)}
      onClick={(event) => { event.stopPropagation(); onClick(reservation) }}
      type="button"
    >
      {conflicted && <span className="conflict-mark" title="Chevauche une autre réservation"><TriangleAlert size={11} /></span>}
      <span className="reservation-time">{timeRange(reservation.starts_at, reservation.ends_at)}</span>
      <span className="reservation-title">{reservation.title}</span>
      {!compact && <span className="reservation-space">{reservation.space_name} · {reservation.organizer}</span>}
      {reservation.status === 'pending' && <span className="reservation-pending-mark">À valider</span>}
    </button>
  )
}
