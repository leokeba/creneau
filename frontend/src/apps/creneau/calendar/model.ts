/** Pure calendar arithmetic: visible ranges, slots, overlaps, event layout. */
import type { CSSProperties } from 'react'
import { addDays, formatDate, localDateTimeValue, startOfDay, startOfMonthGrid, startOfWeek } from '../date'
import type { CalendarView, Reservation } from '../types'

/** Hours shown by the day and week grids: [DAY_START_HOUR, DAY_END_HOUR). */
export const DAY_START_HOUR = 8
export const DAY_END_HOUR = 22
export const HOUR_HEIGHT_PX = 64
export const VISIBLE_HOURS = Array.from({ length: DAY_END_HOUR - DAY_START_HOUR }, (_, index) => index + DAY_START_HOUR)

export type BookingSlot = { startsAt: string; endsAt: string }

/** A one-hour slot on `day` starting `minuteOfDay` minutes after midnight. */
export function slotFor(day: Date, minuteOfDay: number): BookingSlot {
  const start = startOfDay(day)
  start.setMinutes(minuteOfDay)
  const end = new Date(start)
  end.setHours(end.getHours() + 1)
  return { startsAt: localDateTimeValue(start), endsAt: localDateTimeValue(end) }
}

const RANGE_DAYS: Record<CalendarView, number> = { day: 1, week: 7, month: 42, list: 35 }
const STEP_DAYS: Record<Exclude<CalendarView, 'month'>, number> = { day: 1, week: 7, list: 14 }

export function visibleRange(anchor: Date, view: CalendarView) {
  const start = view === 'month' ? startOfMonthGrid(anchor) : view === 'day' ? startOfDay(anchor) : startOfWeek(anchor)
  return { start, end: addDays(start, RANGE_DAYS[view]) }
}

export function movePeriod(anchor: Date, view: CalendarView, direction: 1 | -1) {
  if (view === 'month') return new Date(anchor.getFullYear(), anchor.getMonth() + direction, 1)
  return addDays(anchor, direction * STEP_DAYS[view])
}

export function periodLabel(anchor: Date, view: CalendarView) {
  if (view === 'month' || view === 'list') return formatDate(anchor, { month: 'long', year: 'numeric' })
  if (view === 'day') return formatDate(anchor, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
  const start = startOfWeek(anchor)
  const end = addDays(start, 6)
  if (start.getMonth() === end.getMonth()) {
    return `${start.getDate()} – ${formatDate(end, { day: 'numeric', month: 'long', year: 'numeric' })}`
  }
  return `${formatDate(start, { day: 'numeric', month: 'short' })} – ${formatDate(end, { day: 'numeric', month: 'short', year: 'numeric' })}`
}

const isActive = (reservation: Reservation) => reservation.status === 'pending' || reservation.status === 'approved'

export function overlaps(a: Reservation, b: Reservation) {
  return a.id !== b.id
    && a.space_id === b.space_id
    && new Date(a.starts_at) < new Date(b.ends_at)
    && new Date(a.ends_at) > new Date(b.starts_at)
}

/** Ids of active reservations that overlap another active one in the same space. */
export function conflictedIds(reservations: Reservation[]) {
  const active = reservations.filter(isActive)
  const ids = new Set<string>()
  active.forEach((reservation, index) => {
    for (const other of active.slice(index + 1)) {
      if (overlaps(reservation, other)) {
        ids.add(reservation.id)
        ids.add(other.id)
      }
    }
  })
  return ids
}

export type PositionedEvent = {
  reservation: Reservation
  visibleStart: number
  visibleEnd: number
  /** Side-by-side column within a cluster of overlapping events. */
  lane: number
  laneCount: number
}

/** Places a day's events in lanes so overlapping ones sit side by side. */
export function layoutDayEvents(reservations: Reservation[], day: Date): PositionedEvent[] {
  const opening = new Date(day.getFullYear(), day.getMonth(), day.getDate(), DAY_START_HOUR).getTime()
  const closing = new Date(day.getFullYear(), day.getMonth(), day.getDate(), DAY_END_HOUR).getTime()
  const visible = reservations
    .map((reservation) => ({
      reservation,
      visibleStart: Math.max(new Date(reservation.starts_at).getTime(), opening),
      visibleEnd: Math.min(new Date(reservation.ends_at).getTime(), closing),
    }))
    .filter((event) => event.visibleEnd > event.visibleStart)
    .sort((a, b) => a.visibleStart - b.visibleStart)

  const positioned: PositionedEvent[] = []
  let cluster: typeof visible = []
  let clusterEnd = 0

  const placeCluster = () => {
    const laneEnds: number[] = []
    const lanes = cluster.map((event) => {
      let lane = laneEnds.findIndex((end) => end <= event.visibleStart)
      if (lane < 0) lane = laneEnds.length
      laneEnds[lane] = event.visibleEnd
      return lane
    })
    cluster.forEach((event, index) => positioned.push({ ...event, lane: lanes[index] ?? 0, laneCount: laneEnds.length }))
    cluster = []
    clusterEnd = 0
  }

  for (const event of visible) {
    if (cluster.length > 0 && event.visibleStart >= clusterEnd) placeCluster()
    cluster.push(event)
    clusterEnd = Math.max(clusterEnd, event.visibleEnd)
  }
  if (cluster.length > 0) placeCluster()
  return positioned
}

/** Exposes the space colour to CSS as `--space-color`. */
export const spaceColor = (reservation: Reservation) => ({ '--space-color': reservation.space_color }) as CSSProperties

export const conflictLabel = (reservation: Reservation, conflicted: boolean) =>
  `${reservation.title}${conflicted ? ', chevauche une autre réservation' : ''}`
