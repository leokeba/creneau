import { useMemo, type CSSProperties } from 'react'
import { Plus, TriangleAlert } from 'lucide-react'
import { addDays, dateKey, formatDate, overlapsDay, startOfDay, startOfWeek, WEEKDAY_SHORT, weekdayIndex } from '../date'
import { useToday } from '../../../core/useToday'
import type { Reservation } from '../types'
import {
  DAY_START_HOUR,
  HOUR_HEIGHT_PX,
  VISIBLE_HOURS,
  conflictedIds,
  layoutDayEvents,
  slotFor,
  type BookingSlot,
} from './model'
import { ReservationCard } from './ReservationCard'

const MIN_EVENT_MINUTES = 35
const GRID_HEIGHT_PX = VISIBLE_HOURS.length * HOUR_HEIGHT_PX

export function TimeGridCalendar({
  view,
  anchor,
  reservations,
  onSelect,
  onCreate,
}: {
  view: 'day' | 'week'
  anchor: Date
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
  onCreate: (slot: BookingSlot) => void
}) {
  const first = view === 'day' ? startOfDay(anchor) : startOfWeek(anchor)
  const days = Array.from({ length: view === 'day' ? 1 : 7 }, (_, index) => addDays(first, index))
  const conflicted = useMemo(() => conflictedIds(reservations), [reservations])
  const todayKey = dateKey(useToday())
  const dayCount = { '--day-count': days.length } as CSSProperties
  const eventsOn = (day: Date) => reservations.filter((item) => overlapsDay(item.starts_at, item.ends_at, day))

  return (
    <div className={`week-calendar ${view === 'day' ? 'is-day' : ''}`}>
      <div className="week-header" style={dayCount}>
        <div className="time-gutter" />
        {days.map((day) => (
          <div className={`week-day-heading ${dateKey(day) === todayKey ? 'is-today' : ''}`} key={dateKey(day)}>
            <span>{WEEKDAY_SHORT[weekdayIndex(day)]}</span>
            <strong>{day.getDate()}</strong>
          </div>
        ))}
      </div>
      <div className="week-body" style={dayCount}>
        <div className="hour-labels">
          {VISIBLE_HOURS.map((hour) => <span key={hour}>{String(hour).padStart(2, '0')} h</span>)}
        </div>
        {days.map((day) => {
          const opening = new Date(day.getFullYear(), day.getMonth(), day.getDate(), DAY_START_HOUR).getTime()
          return (
            <div className={`day-column ${dateKey(day) === todayKey ? 'is-today' : ''}`} key={dateKey(day)}>
              {VISIBLE_HOURS.map((hour) => (
                <button
                  aria-label={`Créer une demande le ${formatDate(day, { day: 'numeric', month: 'long' })} à ${hour} h`}
                  className="hour-line"
                  key={hour}
                  onClick={(event) => {
                    const rect = event.currentTarget.getBoundingClientRect()
                    const lowerHalf = event.clientY - rect.top >= rect.height / 2
                    onCreate(slotFor(day, hour * 60 + (lowerHalf ? 30 : 0)))
                  }}
                  type="button"
                />
              ))}
              {layoutDayEvents(eventsOn(day), day).map(({ reservation, visibleStart, visibleEnd, lane, laneCount }) => {
                const top = ((visibleStart - opening) / 3_600_000) * HOUR_HEIGHT_PX
                const height = (Math.max(MIN_EVENT_MINUTES, (visibleEnd - visibleStart) / 60_000) / 60) * HOUR_HEIGHT_PX
                return (
                  <div
                    className="week-event"
                    key={reservation.id}
                    style={{
                      top: `${top}px`,
                      height: `${Math.min(height, GRID_HEIGHT_PX - top)}px`,
                      left: `calc(${lane * (100 / laneCount)}% + 3px)`,
                      width: `calc(${100 / laneCount}% - 6px)`,
                    }}
                  >
                    <ReservationCard compact conflicted={conflicted.has(reservation.id)} reservation={reservation} onClick={onSelect} />
                  </div>
                )
              })}
            </div>
          )
        })}
      </div>
      <div className="mobile-week-list">
        {days.map((day) => {
          const dayEvents = eventsOn(day)
          return (
            <section className="mobile-day-group" key={dateKey(day)}>
              <div className="mobile-day-label">{formatDate(day, { weekday: 'long', day: 'numeric', month: 'long' })}</div>
              {dayEvents.length === 0
                ? <p className="mobile-day-empty">Rien de prévu</p>
                : dayEvents.map((reservation) => <ReservationCard conflicted={conflicted.has(reservation.id)} key={reservation.id} reservation={reservation} onClick={onSelect} />)}
              <button className="mobile-add-slot" onClick={() => onCreate(slotFor(day, 10 * 60))} type="button">
                <Plus size={14} /> Ajouter une réservation
              </button>
            </section>
          )
        })}
      </div>
      <div className="week-footnote">
        <span className="legend-dot pending" /> Demande en attente
        <span className="legend-dot approved" /> Réservation confirmée
        <span className="legend-conflict"><TriangleAlert size={12} /> Chevauchement</span>
      </div>
    </div>
  )
}
