import { useMemo } from 'react'
import { TriangleAlert } from 'lucide-react'
import { addDays, dateKey, formatDate, overlapsDay, startOfMonthGrid, WEEKDAY_SHORT } from '../date'
import { useToday } from '../../../core/useToday'
import type { Reservation } from '../types'
import { conflictLabel, conflictedIds, slotFor, spaceColor, type BookingSlot } from './model'

const VISIBLE_PER_DAY = 3

export function MonthCalendar({
  anchor,
  reservations,
  onSelect,
  onCreate,
}: {
  anchor: Date
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
  onCreate: (slot: BookingSlot) => void
}) {
  const gridStart = startOfMonthGrid(anchor)
  const days = Array.from({ length: 42 }, (_, index) => addDays(gridStart, index))
  const conflicted = useMemo(() => conflictedIds(reservations), [reservations])
  const todayKey = dateKey(useToday())

  return (
    <div className="month-calendar">
      <div className="month-weekdays">{WEEKDAY_SHORT.map((day) => <span key={day}>{day}</span>)}</div>
      <div className="month-grid">
        {days.map((day) => {
          const key = dateKey(day)
          const items = reservations.filter((item) => overlapsDay(item.starts_at, item.ends_at, day))
          return (
            <div className={`month-cell ${day.getMonth() !== anchor.getMonth() ? 'outside-month' : ''} ${key === todayKey ? 'is-today' : ''}`} key={key}>
              <button
                aria-label={`Ajouter une réservation le ${formatDate(day, { day: 'numeric', month: 'long' })}`}
                className="month-day-number"
                onClick={() => onCreate(slotFor(day, 10 * 60))}
                type="button"
              >
                {day.getDate()}
              </button>
              <div className="month-items">
                {items.slice(0, VISIBLE_PER_DAY).map((reservation) => {
                  const isConflicted = conflicted.has(reservation.id)
                  return (
                    <button
                      aria-label={conflictLabel(reservation, isConflicted)}
                      className={`month-event status-card-${reservation.status} ${isConflicted ? 'is-conflicted' : ''}`}
                      key={reservation.id}
                      onClick={() => onSelect(reservation)}
                      style={spaceColor(reservation)}
                      type="button"
                    >
                      <span />
                      {reservation.title}
                      {isConflicted && <TriangleAlert aria-label="Chevauchement" size={11} />}
                    </button>
                  )
                })}
                {items.length > VISIBLE_PER_DAY && <span className="more-events">+{items.length - VISIBLE_PER_DAY} autres</span>}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
