import { ChevronRight } from 'lucide-react'
import { EmptyState } from '../../core/ui'
import { formatDate, timeRange } from './date'
import { StatusTag } from './StatusTag'
import type { Reservation } from './types'
import './MyReservations.css'

export function MyReservations({
  reservations,
  onSelect,
}: {
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
}) {
  if (reservations.length === 0) {
    return <EmptyState title="Pas encore de demande" text="Vos réservations et demandes apparaîtront ici." />
  }
  return (
    <div className="mine-list">
      {reservations.map((reservation) => {
        const start = new Date(reservation.starts_at)
        return (
          <button className="mine-row" key={reservation.id} onClick={() => onSelect(reservation)} type="button">
            <span className="mine-date">
              <strong>{formatDate(start, { day: '2-digit' })}</strong>
              {formatDate(start, { month: 'short' })}
            </span>
            <span className="mine-info">
              <strong>{reservation.title}</strong>
              <span>{reservation.space_name} · {timeRange(reservation.starts_at, reservation.ends_at)}</span>
            </span>
            <StatusTag status={reservation.status} />
            <ChevronRight size={16} />
          </button>
        )
      })}
    </div>
  )
}
