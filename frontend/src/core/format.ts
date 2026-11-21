/** Locale formatting shared across apps (the interface is in French). */

export const LOCALE = 'fr-FR'

export function formatDate(date: Date, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat(LOCALE, options).format(date)
}
