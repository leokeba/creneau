import { LOCALE } from '../../core/format'

export { formatDate } from '../../core/format'

export const pad = (value: number) => String(value).padStart(2, '0')

export const WEEKDAY_SHORT = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim']
export const WEEKDAY_LONG = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']

/** Monday-based weekday index (0 = Monday), matching the server's recurrence weekdays. */
export const weekdayIndex = (date: Date) => (date.getDay() + 6) % 7

export function dateKey(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function startOfDay(date: Date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate())
}

export function startOfWeek(date: Date) {
  const result = startOfDay(date)
  result.setDate(result.getDate() - weekdayIndex(result))
  return result
}

export function addDays(date: Date, amount: number) {
  const result = new Date(date)
  result.setDate(result.getDate() + amount)
  return result
}

export function startOfMonthGrid(date: Date) {
  return startOfWeek(new Date(date.getFullYear(), date.getMonth(), 1))
}

/** Value for an `<input type="datetime-local">`. */
export function localDateTimeValue(date: Date) {
  return `${dateKey(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function dateTimeToIso(value: string) {
  return new Date(value).toISOString()
}

export function overlapsDay(starts: string, ends: string, day: Date) {
  const dayStart = startOfDay(day)
  return new Date(starts) < addDays(dayStart, 1) && new Date(ends) > dayStart
}

const timeFormatter = new Intl.DateTimeFormat(LOCALE, { hour: '2-digit', minute: '2-digit' })

export function timeRange(start: string, end: string) {
  return `${timeFormatter.format(new Date(start))} – ${timeFormatter.format(new Date(end))}`
}

/** A one-hour slot starting at the next half hour, one hour from now. */
export function defaultTimes() {
  const start = new Date()
  start.setMinutes(Math.ceil((start.getMinutes() + 1) / 30) * 30, 0, 0)
  start.setHours(start.getHours() + 1)
  const end = new Date(start)
  end.setHours(end.getHours() + 1)
  return { start: localDateTimeValue(start), end: localDateTimeValue(end) }
}
