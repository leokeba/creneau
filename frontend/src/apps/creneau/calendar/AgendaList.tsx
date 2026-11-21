import { useMemo } from 'react'
import { ChevronRight, TriangleAlert } from 'lucide-react'
import { EmptyState } from '../../../core/ui'
import { dateKey, formatDate, timeRange, WEEKDAY_LONG, weekdayIndex } from '../date'
import { StatusTag } from '../StatusTag'
import type { Reservation } from '../types'
import { conflictedIds } from './model'

export function AgendaList({
  reservations,
  onSelect,
}: {
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
}) {
  const conflicted = useMemo(() => conflictedIds(reservations), [reservations])
  const groups = useMemo(() => {
    const byDay = new Map<string, Reservation[]>()
    for (const reservation of reservations) {
      const key = dateKey(new Date(reservation.starts_at))
      byDay.set(key, [...(byDay.get(key) ?? []), reservation])
    }
    return [...byDay.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [reservations])

  if (groups.length === 0) {
    return <EmptyState title="L’agenda est encore libre" text="C’est le bon moment pour proposer une activité." />
  }
  return (
    <div className="agenda-list">
      {groups.map(([key, items]) => {
        const day = new Date(`${key}T12:00:00`)
        return (
          <section className="agenda-day-group" key={key}>
            <div className="agenda-day-label">
              <strong>{WEEKDAY_LONG[weekdayIndex(day)]}</strong>
              <span>{formatDate(day, { day: 'numeric', month: 'long' })}</span>
            </div>
            <div className="agenda-day-items">
              {items.map((reservation) => (
                <button className={`agenda-row ${conflicted.has(reservation.id) ? 'is-conflicted' : ''}`} key={reservation.id} onClick={() => onSelect(reservation)} type="button">
                  <span className="agenda-row-time">{timeRange(reservation.starts_at, reservation.ends_at)}</span>
                  <span className="agenda-row-dot" style={{ backgroundColor: reservation.space_color }} />
                  <span className="agenda-row-title">{reservation.title}</span>
                  <span className="agenda-row-space">{reservation.space_name}</span>
                  {conflicted.has(reservation.id) && <span className="agenda-conflict"><TriangleAlert aria-label="Chevauchement" size={12} /></span>}
                  <StatusTag status={reservation.status} />
                  <ChevronRight size={16} />
                </button>
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}
