import { useState, type FormEvent } from 'react'
import { CircleHelp } from 'lucide-react'
import { messageFrom } from '../../core/api'
import { CloseButton, Modal } from '../../core/ui'
import type { BookingSlot } from './calendar/model'
import { dateTimeToIso, defaultTimes, localDateTimeValue } from './date'
import { RecurrenceFields, type RecurrenceDraft } from './RecurrenceFields'
import type { Recurrence, RecurrenceChange, Reservation, ReservationCreate, ReservationEdit, Scope, Space } from './types'
import './BookingModal.css'

const SCOPE_LABELS: Record<Scope, string> = {
  one: 'Cette occurrence uniquement',
  following: 'Cette occurrence et les suivantes',
  series: 'Toute la série',
}

function toRecurrence(draft: RecurrenceDraft): Recurrence | null {
  if (draft.frequency === 'none') return null
  return {
    frequency: draft.frequency,
    ...(draft.frequency === 'custom' ? { weekdays: draft.weekdays } : {}),
    until_date: draft.untilDate,
  }
}

const sameInstant = (inputValue: string, stored: string) => dateTimeToIso(inputValue) === new Date(stored).toISOString()

/**
 * Creates a request, or edits an existing one. Admins editing a recurring
 * booking also choose a scope and can change the recurrence rule.
 */
export function BookingModal({
  reservation,
  initialSlot,
  spaces,
  isAdmin,
  busy,
  onClose,
  onCreate,
  onEdit,
  onChangeRecurrence,
}: {
  reservation?: Reservation
  initialSlot?: BookingSlot
  spaces: Space[]
  isAdmin: boolean
  busy: boolean
  onClose: () => void
  onCreate: (body: ReservationCreate) => Promise<void>
  onEdit: (body: ReservationEdit) => Promise<void>
  onChangeRecurrence: (body: RecurrenceChange) => Promise<void>
}) {
  const [fallback] = useState(defaultTimes)
  const [title, setTitle] = useState(reservation?.title ?? '')
  const [description, setDescription] = useState(reservation?.description ?? '')
  const [spaceId, setSpaceId] = useState(reservation?.space_id ?? spaces[0]?.id ?? '')
  const [startsAt, setStartsAt] = useState(reservation ? localDateTimeValue(new Date(reservation.starts_at)) : initialSlot?.startsAt ?? fallback.start)
  const [endsAt, setEndsAt] = useState(reservation ? localDateTimeValue(new Date(reservation.ends_at)) : initialSlot?.endsAt ?? fallback.end)
  const [recurrence, setRecurrence] = useState<RecurrenceDraft>({
    frequency: reservation?.recurrence_frequency ?? (reservation?.series_id ? 'weekly' : 'none'),
    weekdays: reservation?.recurrence_weekdays ?? [],
    untilDate: reservation?.recurrence_until ?? '',
  })
  const [scope, setScope] = useState<Scope>('one')
  const [recurrenceScope, setRecurrenceScope] = useState<RecurrenceChange['scope']>('series')
  const [error, setError] = useState('')

  const creating = reservation === undefined
  const editsSeries = Boolean(isAdmin && reservation?.series_id)

  async function attempt(action: () => Promise<void>) {
    setError('')
    try {
      await action()
    } catch (saveError) {
      setError(messageFrom(saveError))
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (creating) {
      void attempt(() => onCreate({
        title,
        description,
        space_id: spaceId,
        starts_at: dateTimeToIso(startsAt),
        ends_at: dateTimeToIso(endsAt),
        recurrence: toRecurrence(recurrence),
      }))
      return
    }
    // Send only what changed, so a series edit never overwrites untouched fields.
    const edit: ReservationEdit = { scope: editsSeries ? scope : 'one' }
    if (title !== reservation.title) edit.title = title
    if (description !== reservation.description) edit.description = description
    if (spaceId !== reservation.space_id) edit.space_id = spaceId
    if (!sameInstant(startsAt, reservation.starts_at)) edit.starts_at = dateTimeToIso(startsAt)
    if (!sameInstant(endsAt, reservation.ends_at)) edit.ends_at = dateTimeToIso(endsAt)
    if (Object.keys(edit).length === 1) {
      setError('Aucune modification à enregistrer.')
      return
    }
    void attempt(() => onEdit(edit))
  }

  function applyRecurrence() {
    const rule = toRecurrence(recurrence)
    if (!rule) return
    void attempt(() => onChangeRecurrence({
      scope: recurrenceScope,
      space_id: spaceId,
      starts_at: dateTimeToIso(startsAt),
      ends_at: dateTimeToIso(endsAt),
      recurrence: rule,
    }))
  }

  const heading = creating ? 'Nouvelle demande' : isAdmin ? 'Modifier la réservation' : 'Modifier ma demande'
  return (
    <Modal className="booking-modal" labelledBy="booking-title" onClose={onClose}>
      <div className="modal-top">
        <div><span className="eyebrow">AGENDA PARTAGÉ</span><h2 id="booking-title">{heading}</h2></div>
        <CloseButton onClick={onClose} />
      </div>
      <form className="form-stack" onSubmit={submit}>
        <label>Titre de l’activité<input autoFocus maxLength={120} minLength={2} onChange={(event) => setTitle(event.target.value)} required value={title} /></label>
        <label>Description <span className="optional">(facultatif)</span><textarea maxLength={1000} onChange={(event) => setDescription(event.target.value)} rows={2} value={description} /></label>
        <label>Espace<select onChange={(event) => setSpaceId(event.target.value)} required value={spaceId}>{spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}</select></label>
        <div className="form-row">
          <label>Début<input onChange={(event) => setStartsAt(event.target.value)} required type="datetime-local" value={startsAt} /></label>
          <label>Fin<input onChange={(event) => setEndsAt(event.target.value)} required type="datetime-local" value={endsAt} /></label>
        </div>

        {creating && <RecurrenceFields allowNone onChange={setRecurrence} value={recurrence} />}

        {editsSeries && (
          <>
            <label>Appliquer la modification à
              <select onChange={(event) => setScope(event.target.value as Scope)} value={scope}>
                {(Object.keys(SCOPE_LABELS) as Scope[]).map((option) => <option key={option} value={option}>{SCOPE_LABELS[option]}</option>)}
              </select>
            </label>
            <div className="recurrence-editor">
              <div className="recurrence-editor-heading"><strong>Modifier la répétition</strong><span>Conservez les exceptions déjà déplacées.</span></div>
              <RecurrenceFields allowNone={false} onChange={setRecurrence} showUntil={false} value={recurrence} />
              <div className="form-row">
                <label>Modifier à partir du
                  <select onChange={(event) => setRecurrenceScope(event.target.value as RecurrenceChange['scope'])} value={recurrenceScope}>
                    <option value="following">{SCOPE_LABELS.following}</option>
                    <option value="series">{SCOPE_LABELS.series}</option>
                  </select>
                </label>
                <label>Répéter jusqu’au<input onChange={(event) => setRecurrence({ ...recurrence, untilDate: event.target.value })} type="date" value={recurrence.untilDate} /></label>
              </div>
              <button
                className="button button-quiet"
                disabled={busy || !recurrence.untilDate || (recurrence.frequency === 'custom' && recurrence.weekdays.length === 0)}
                onClick={applyRecurrence}
                type="button"
              >
                Appliquer la répétition
              </button>
            </div>
          </>
        )}

        {creating && <p className="request-hint"><CircleHelp size={15} /> Votre demande sera visible dans l’agenda après sa création.</p>}
        {editsSeries && <p className="request-hint"><CircleHelp size={15} /> Les occurrences déplacées manuellement resteront des exceptions lors des prochaines modifications.</p>}
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button className="button button-quiet" onClick={onClose} type="button">Annuler</button>
          <button className="button button-primary" disabled={busy || spaces.length === 0} type="submit">
            {busy ? 'Enregistrement…' : creating ? 'Envoyer la demande' : 'Enregistrer'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
