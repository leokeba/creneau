import { WEEKDAY_SHORT } from './date'
import type { Frequency } from './types'

export type RecurrenceDraft = {
  frequency: Frequency | 'none'
  weekdays: number[]
  untilDate: string
}

const FREQUENCY_LABELS: Record<Frequency, string> = {
  weekly: 'Chaque semaine',
  biweekly: 'Toutes les deux semaines',
  custom: 'Jours personnalisés',
}

/** Frequency, weekday picker and end date. `allowNone` offers "Aucune". */
export function RecurrenceFields({
  value,
  onChange,
  allowNone,
  showUntil = true,
}: {
  value: RecurrenceDraft
  onChange: (next: RecurrenceDraft) => void
  allowNone: boolean
  showUntil?: boolean
}) {
  const toggleDay = (day: number, checked: boolean) => onChange({
    ...value,
    weekdays: checked ? [...value.weekdays, day] : value.weekdays.filter((item) => item !== day),
  })

  return (
    <>
      <label>Répétition
        <select onChange={(event) => onChange({ ...value, frequency: event.target.value as RecurrenceDraft['frequency'] })} value={value.frequency}>
          {allowNone && <option value="none">Aucune</option>}
          {(Object.keys(FREQUENCY_LABELS) as Frequency[]).map((frequency) => (
            <option key={frequency} value={frequency}>{FREQUENCY_LABELS[frequency]}</option>
          ))}
        </select>
      </label>
      {value.frequency === 'custom' && (
        <fieldset className="weekday-picker">
          <legend>Répéter le</legend>
          {WEEKDAY_SHORT.map((label, day) => (
            <label key={label}>
              <input checked={value.weekdays.includes(day)} onChange={(event) => toggleDay(day, event.target.checked)} type="checkbox" />
              {label}
            </label>
          ))}
        </fieldset>
      )}
      {showUntil && value.frequency !== 'none' && (
        <label>Répéter jusqu’au<input onChange={(event) => onChange({ ...value, untilDate: event.target.value })} required type="date" value={value.untilDate} /></label>
      )}
    </>
  )
}
