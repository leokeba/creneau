export const pad = (value: number) => String(value).padStart(2, '0')

export function dateKey(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function startOfWeek(date: Date) {
  const result = new Date(date.getFullYear(), date.getMonth(), date.getDate())
  result.setDate(result.getDate() - ((result.getDay() + 6) % 7))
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

export function localDateTimeValue(date: Date) {
  return `${dateKey(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function dateTimeToIso(value: string) {
  return new Date(value).toISOString()
}

export function formatDate(date: Date, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat('fr-FR', options).format(date)
}

export function timeRange(start: string, end: string) {
  const formatter = new Intl.DateTimeFormat('fr-FR', {
    hour: '2-digit',
    minute: '2-digit',
  })
  return `${formatter.format(new Date(start))} – ${formatter.format(new Date(end))}`
}

export function defaultTimes() {
  const start = new Date()
  start.setMinutes(Math.ceil((start.getMinutes() + 1) / 30) * 30, 0, 0)
  start.setHours(start.getHours() + 1)
  const end = new Date(start)
  end.setHours(end.getHours() + 1)
  return { start: localDateTimeValue(start), end: localDateTimeValue(end) }
}
