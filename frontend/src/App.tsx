import { useCallback, useEffect, useMemo, useState, type CSSProperties, type FormEvent } from 'react'
import {
  ArrowRight,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Clock3,
  Copy,
  DoorOpen,
  LogOut,
  Menu,
  Plus,
  RotateCcw,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TriangleAlert,
  UserRound,
  UserPlus,
  UsersRound,
  X,
  XCircle,
} from 'lucide-react'
import { ApiError, api } from './api'
import { addDays, dateKey, dateTimeToIso, defaultTimes, formatDate, localDateTimeValue, startOfMonthGrid, startOfWeek, timeRange } from './date'
import type { CalendarView, Invitation, Member, Page, RecurrenceFrequency, Reservation, Space, User } from './types'
import './App.css'

const weekDays = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim']
const fullWeekDays = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']
const hours = Array.from({ length: 14 }, (_, index) => index + 8)

type BookingSlot = { startsAt: string; endsAt: string }

function slotFor(day: Date, minuteOfDay: number): BookingSlot {
  const start = new Date(day.getFullYear(), day.getMonth(), day.getDate())
  start.setMinutes(minuteOfDay)
  const end = new Date(start)
  end.setHours(end.getHours() + 1)
  return { startsAt: localDateTimeValue(start), endsAt: localDateTimeValue(end) }
}

function getConflictedIds(reservations: Reservation[]) {
  const conflicts = new Set<string>()
  for (let index = 0; index < reservations.length; index += 1) {
    const reservation = reservations[index]
    if (!reservation || !['pending', 'approved'].includes(reservation.status)) continue
    for (let otherIndex = index + 1; otherIndex < reservations.length; otherIndex += 1) {
      const other = reservations[otherIndex]
      if (
        other
        && reservation.space_id === other.space_id
        && ['pending', 'approved'].includes(other.status)
        && new Date(reservation.starts_at) < new Date(other.ends_at)
        && new Date(reservation.ends_at) > new Date(other.starts_at)
      ) {
        conflicts.add(reservation.id)
        conflicts.add(other.id)
      }
    }
  }
  return conflicts
}

type PositionedEvent = {
  reservation: Reservation
  visibleStart: number
  visibleEnd: number
  lane: number
  laneCount: number
}

function layoutDayEvents(reservations: Reservation[], day: Date): PositionedEvent[] {
  const opening = new Date(day.getFullYear(), day.getMonth(), day.getDate(), 8).getTime()
  const closing = new Date(day.getFullYear(), day.getMonth(), day.getDate(), 22).getTime()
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
    if (cluster.length === 0) return
    const laneEnds: number[] = []
    const assignments = cluster.map((event) => {
      let lane = laneEnds.findIndex((end) => end <= event.visibleStart)
      if (lane < 0) lane = laneEnds.length
      laneEnds[lane] = event.visibleEnd
      return lane
    })
    cluster.forEach((event, index) => {
      positioned.push({
        ...event,
        lane: assignments[index] ?? 0,
        laneCount: laneEnds.length,
      })
    })
    cluster = []
    clusterEnd = 0
  }

  for (const event of visible) {
    if (cluster.length > 0 && event.visibleStart >= clusterEnd) placeCluster()
    cluster.push(event)
    clusterEnd = Math.max(clusterEnd, event.visibleEnd)
  }
  placeCluster()
  return positioned
}

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : 'Une erreur est survenue. Réessayez.'
}

function getRange(anchor: Date, view: CalendarView) {
  const start = view === 'month'
    ? startOfMonthGrid(anchor)
    : view === 'day'
      ? new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate())
      : startOfWeek(anchor)
  return { start, end: addDays(start, view === 'month' ? 42 : view === 'day' ? 1 : view === 'week' ? 7 : 35) }
}

function getPeriodLabel(anchor: Date, view: CalendarView) {
  if (view === 'month') return formatDate(anchor, { month: 'long', year: 'numeric' })
  if (view === 'list') return formatDate(anchor, { month: 'long', year: 'numeric' })
  if (view === 'day') return formatDate(anchor, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
  const start = startOfWeek(anchor)
  const end = addDays(start, 6)
  if (start.getMonth() === end.getMonth()) {
    return `${start.getDate()} – ${formatDate(end, { day: 'numeric', month: 'long', year: 'numeric' })}`
  }
  return `${formatDate(start, { day: 'numeric', month: 'short' })} – ${formatDate(end, { day: 'numeric', month: 'short', year: 'numeric' })}`
}

function periodMove(anchor: Date, view: CalendarView, direction: number) {
  if (view === 'month') {
    return new Date(anchor.getFullYear(), anchor.getMonth() + direction, 1)
  }
  return addDays(anchor, direction * (view === 'day' ? 1 : view === 'week' ? 7 : 14))
}

function AuthScreen({ onAuthenticated }: { onAuthenticated: (user: User) => void }) {
  const inviteToken = new URLSearchParams(window.location.search).get('invite') ?? ''
  const [mode, setMode] = useState<'login' | 'register'>('register')
  const [hasUsers, setHasUsers] = useState(false)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    api.session().then((session) => {
      setHasUsers(session.has_users)
      setMode(inviteToken || !session.has_users ? 'register' : 'login')
    }).catch((sessionError: unknown) => setError(messageFrom(sessionError)))
  }, [inviteToken])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      const result = mode === 'register'
        ? await api.register({ name, email, password, ...(inviteToken ? { invite_token: inviteToken } : {}) })
        : await api.login({ email, password })
      if (inviteToken) window.history.replaceState(null, '', window.location.pathname)
      onAuthenticated(result.user)
    } catch (submitError) {
      setError(messageFrom(submitError))
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-brand"><span className="brand-mark"><CalendarDays size={20} /></span> créneau</div>
      <section className="auth-card">
        <div className="eyebrow"><Sparkles size={14} /> LE LIEU, EN COMMUN</div>
        <h1>{mode === 'register' ? inviteToken ? 'Vous êtes invité au lieu.' : 'Bienvenue au lieu.' : 'Heureux de vous revoir.'}</h1>
        <p className="auth-intro">
          {mode === 'register'
            ? inviteToken
              ? 'Créez votre compte pour rejoindre l’agenda partagé.'
              : 'L’agenda partagé pour faire vivre les espaces ensemble.'
            : 'Connectez-vous pour retrouver l’agenda partagé.'}
        </p>
        <form className="form-stack" onSubmit={submit}>
          {mode === 'register' && (
            <label>
              Votre prénom et nom
              <input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} minLength={2} required />
            </label>
          )}
          <label>
            Adresse e-mail
            <input autoComplete="email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
          </label>
          <label>
            Mot de passe
            <input autoComplete={mode === 'register' ? 'new-password' : 'current-password'} type="password" value={password} onChange={(event) => setPassword(event.target.value)} minLength={mode === 'register' ? 10 : 1} required />
            {mode === 'register' && <span className="field-hint">10 caractères minimum</span>}
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="button button-primary button-wide" disabled={loading} type="submit">
            {loading ? 'Un instant…' : mode === 'register' ? 'Créer mon compte' : 'Se connecter'}
            <ArrowRight size={16} />
          </button>
        </form>
        {(!hasUsers || inviteToken) && (
          <p className="auth-switch">
            {mode === 'register' ? 'Vous avez déjà un compte ?' : 'Vous découvrez le lieu ?'}
            <button type="button" onClick={() => { setError(''); setMode(mode === 'register' ? 'login' : 'register') }}>
              {mode === 'register' ? 'Se connecter' : 'Créer un compte'}
            </button>
          </p>
        )}
        {mode === 'register' && !hasUsers && !inviteToken && (
          <div className="first-account-note"><ShieldCheck size={15} /> Le premier compte créé devient administrateur.</div>
        )}
      </section>
      <p className="auth-footer">Un lieu partagé, des idées en commun.</p>
    </main>
  )
}

function StatusTag({ status }: { status: Reservation['status'] }) {
  const labels = {
    pending: 'En attente',
    approved: 'Confirmée',
    rejected: 'Refusée',
    cancelled: 'Annulée',
  }
  return <span className={`status-tag status-${status}`}><span />{labels[status]}</span>
}

function ReservationCard({
  reservation,
  onClick,
  compact = false,
  conflicted = false,
}: {
  reservation: Reservation
  onClick: (reservation: Reservation) => void
  compact?: boolean
  conflicted?: boolean
}) {
  return (
    <button
      aria-label={`${reservation.title}${conflicted ? ', chevauche une autre réservation' : ''}`}
      className={`reservation-card ${compact ? 'reservation-compact' : ''} ${conflicted ? 'is-conflicted' : ''} status-card-${reservation.status}`}
      style={{ '--space-color': reservation.space_color } as CSSProperties}
      onClick={(event) => { event.stopPropagation(); onClick(reservation) }}
      type="button"
    >
      {conflicted && <span className="conflict-mark" title="Chevauche une autre réservation"><TriangleAlert size={11} /></span>}
      <span className="reservation-time">{timeRange(reservation.starts_at, reservation.ends_at)}</span>
      <span className="reservation-title">{reservation.title}</span>
      {!compact && <span className="reservation-space">{reservation.space_name} · {reservation.organizer}</span>}
      {reservation.status === 'pending' && <span className="reservation-pending-mark">À valider</span>}
    </button>
  )
}

function TimeGridCalendar({
  view,
  anchor,
  todayKey,
  reservations,
  onSelect,
  onCreate,
}: {
  view: 'day' | 'week'
  anchor: Date
  todayKey: string
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
  onCreate: (slot: BookingSlot) => void
}) {
  const weekStart = view === 'day' ? new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate()) : startOfWeek(anchor)
  const days = Array.from({ length: view === 'day' ? 1 : 7 }, (_, index) => addDays(weekStart, index))
  const conflictedIds = useMemo(() => getConflictedIds(reservations), [reservations])

  return (
    <div className={`week-calendar ${view === 'day' ? 'is-day' : ''}`}>
      <div className="week-header" style={{ '--day-count': days.length } as CSSProperties}>
        <div className="time-gutter" />
        {days.map((day, index) => (
          <div className={`week-day-heading ${dateKey(day) === todayKey ? 'is-today' : ''}`} key={dateKey(day)}>
            <span>{weekDays[index]}</span>
            <strong>{day.getDate()}</strong>
          </div>
        ))}
      </div>
      <div className="week-body" style={{ '--day-count': days.length } as CSSProperties}>
        <div className="hour-labels">
          {hours.map((hour) => <span key={hour}>{String(hour).padStart(2, '0')} h</span>)}
        </div>
        {days.map((day) => {
          const dayStart = new Date(day.getFullYear(), day.getMonth(), day.getDate(), 0)
          const dayEnd = addDays(dayStart, 1)
          const dayEvents = reservations.filter((reservation) => (
            new Date(reservation.starts_at) < dayEnd && new Date(reservation.ends_at) > dayStart
          ))
          const positionedEvents = layoutDayEvents(dayEvents, day)
          return (
            <div className={`day-column ${dateKey(day) === todayKey ? 'is-today' : ''}`} key={dateKey(day)}>
              {hours.map((hour) => (
                <button
                  aria-label={`Créer une demande le ${formatDate(day, { day: 'numeric', month: 'long' })} à ${hour} h`}
                  className="hour-line"
                  key={hour}
                  onClick={(event) => {
                    const rect = event.currentTarget.getBoundingClientRect()
                    const minute = hour * 60 + (event.clientY - rect.top >= rect.height / 2 ? 30 : 0)
                    onCreate(slotFor(day, minute))
                  }}
                  type="button"
                />
              ))}
              {positionedEvents.map(({ reservation, visibleStart, visibleEnd, lane, laneCount }) => {
                const offsetMinutes = (visibleStart - new Date(day.getFullYear(), day.getMonth(), day.getDate(), 8).getTime()) / 60000
                const durationMinutes = Math.max(35, (visibleEnd - visibleStart) / 60000)
                return (
                  <div
                    className="week-event"
                    key={reservation.id}
                    style={{
                      top: `${(offsetMinutes / 60) * 64}px`,
                      height: `${Math.min((durationMinutes / 60) * 64, 896 - (offsetMinutes / 60) * 64)}px`,
                      left: `calc(${lane * (100 / laneCount)}% + 3px)`,
                      width: `calc(${100 / laneCount}% - 6px)`,
                    }}
                  >
                    <ReservationCard compact conflicted={conflictedIds.has(reservation.id)} reservation={reservation} onClick={onSelect} />
                  </div>
                )
              })}
            </div>
          )
        })}
      </div>
      <div className="mobile-week-list">
        {days.map((day) => {
          const dayStart = new Date(day.getFullYear(), day.getMonth(), day.getDate())
          const dayEnd = addDays(dayStart, 1)
          const dayEvents = reservations.filter((reservation) => (
            new Date(reservation.starts_at) < dayEnd && new Date(reservation.ends_at) > dayStart
          ))
          return (
            <section className="mobile-day-group" key={dateKey(day)}>
              <div className="mobile-day-label">{formatDate(day, { weekday: 'long', day: 'numeric', month: 'long' })}</div>
              {dayEvents.length === 0
                ? <p className="mobile-day-empty">Rien de prévu</p>
                : dayEvents.map((reservation) => <ReservationCard conflicted={conflictedIds.has(reservation.id)} key={reservation.id} reservation={reservation} onClick={onSelect} />)}
              <button className="mobile-add-slot" onClick={() => onCreate(slotFor(day, 10 * 60))} type="button">
                <Plus size={14} /> Ajouter une réservation
              </button>
            </section>
          )
        })}
      </div>
      <div className="week-footnote"><span className="legend-dot pending" /> Demande en attente <span className="legend-dot approved" /> Réservation confirmée <span className="legend-conflict"><TriangleAlert size={12} /> Chevauchement</span></div>
    </div>
  )
}

function MonthCalendar({
  anchor,
  todayKey,
  reservations,
  onSelect,
  onCreate,
}: {
  anchor: Date
  todayKey: string
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
  onCreate: (slot: BookingSlot) => void
}) {
  const gridStart = startOfMonthGrid(anchor)
  const days = Array.from({ length: 42 }, (_, index) => addDays(gridStart, index))
  const conflictedIds = useMemo(() => getConflictedIds(reservations), [reservations])
  return (
    <div className="month-calendar">
      <div className="month-weekdays">{weekDays.map((day) => <span key={day}>{day}</span>)}</div>
      <div className="month-grid">
        {days.map((day) => {
          const dayKey = dateKey(day)
          const items = reservations.filter((reservation) => (
            new Date(reservation.starts_at) < addDays(day, 1)
            && new Date(reservation.ends_at) > day
          ))
          return (
            <div className={`month-cell ${day.getMonth() !== anchor.getMonth() ? 'outside-month' : ''} ${dayKey === todayKey ? 'is-today' : ''}`} key={dayKey}>
              <button
                aria-label={`Ajouter une réservation le ${formatDate(day, { day: 'numeric', month: 'long' })}`}
                className="month-day-number"
                onClick={() => onCreate(slotFor(day, 10 * 60))}
                type="button"
              >
                {day.getDate()}
              </button>
              <div className="month-items">
                {items.slice(0, 3).map((reservation) => (
                  <button
                    aria-label={`${reservation.title}${conflictedIds.has(reservation.id) ? ', chevauche une autre réservation' : ''}`}
                    className={`month-event status-card-${reservation.status} ${conflictedIds.has(reservation.id) ? 'is-conflicted' : ''}`}
                    key={reservation.id}
                    onClick={() => onSelect(reservation)}
                    style={{ '--space-color': reservation.space_color } as CSSProperties}
                    type="button"
                  >
                    <span />
                    {reservation.title}
                    {conflictedIds.has(reservation.id) && <TriangleAlert aria-label="Chevauchement" size={11} />}
                  </button>
                ))}
                {items.length > 3 && <span className="more-events">+{items.length - 3} autres</span>}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function AgendaList({
  reservations,
  onSelect,
}: {
  reservations: Reservation[]
  onSelect: (reservation: Reservation) => void
}) {
  const conflictedIds = useMemo(() => getConflictedIds(reservations), [reservations])
  const groups = useMemo(() => {
    const map = new Map<string, Reservation[]>()
    for (const reservation of reservations) {
      const key = dateKey(new Date(reservation.starts_at))
      map.set(key, [...(map.get(key) ?? []), reservation])
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [reservations])
  if (groups.length === 0) {
    return <EmptyState title="L’agenda est encore libre" text="C’est le bon moment pour proposer une activité." />
  }
  return (
    <div className="agenda-list">
      {groups.map(([key, items]) => {
        const day = new Date(`${key}T12:00:00`)
        const index = (day.getDay() + 6) % 7
        return (
          <section className="agenda-day-group" key={key}>
            <div className="agenda-day-label">
              <strong>{fullWeekDays[index]}</strong>
              <span>{formatDate(day, { day: 'numeric', month: 'long' })}</span>
            </div>
            <div className="agenda-day-items">
              {items.map((reservation) => (
                <button className={`agenda-row ${conflictedIds.has(reservation.id) ? 'is-conflicted' : ''}`} key={reservation.id} onClick={() => onSelect(reservation)} type="button">
                  <span className="agenda-row-time">{timeRange(reservation.starts_at, reservation.ends_at)}</span>
                  <span className="agenda-row-dot" style={{ backgroundColor: reservation.space_color }} />
                  <span className="agenda-row-title">{reservation.title}</span>
                  <span className="agenda-row-space">{reservation.space_name}</span>
                  {conflictedIds.has(reservation.id) && <span className="agenda-conflict"><TriangleAlert aria-label="Chevauchement" size={12} /></span>}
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

function EmptyState({ title, text }: { title: string; text: string }) {
  return <div className="empty-state"><div className="empty-icon"><CalendarDays size={22} /></div><h3>{title}</h3><p>{text}</p></div>
}

function RequestBoard({
  requests,
  events,
  onSelect,
  onApprove,
  onReject,
}: {
  requests: Reservation[]
  events: Reservation[]
  onSelect: (reservation: Reservation) => void
  onApprove: (reservation: Reservation) => void
  onReject: (reservation: Reservation) => void
}) {
  if (requests.length === 0) {
    return <EmptyState title="Tout est à jour" text="Les nouvelles demandes apparaîtront ici." />
  }
  return (
    <div className="request-list">
      {requests.map((reservation) => {
        const conflicts = events.filter((event) => (
          event.id !== reservation.id
          && event.space_id === reservation.space_id
          && event.status !== 'rejected'
          && new Date(event.starts_at) < new Date(reservation.ends_at)
          && new Date(event.ends_at) > new Date(reservation.starts_at)
        ))
        return (
          <article className="request-card" key={reservation.id}>
            <div className="request-card-main">
              <div className="request-card-date">
                <strong>{formatDate(new Date(reservation.starts_at), { day: '2-digit' })}</strong>
                <span>{formatDate(new Date(reservation.starts_at), { month: 'short' })}</span>
              </div>
              <div className="request-card-content">
                <div className="request-card-title-line">
                  <h3>{reservation.title}</h3>
                  <StatusTag status={reservation.status} />
                </div>
                <p>{reservation.space_name} <span>·</span> {timeRange(reservation.starts_at, reservation.ends_at)}</p>
                <p className="request-organizer"><UserRound size={14} /> Demande de {reservation.organizer}</p>
                {reservation.description && <p className="request-description">{reservation.description}</p>}
                {conflicts.length > 0 && (
                  <div className="conflict-alert"><SlidersHorizontal size={15} /> Chevauche {conflicts.map((item) => item.title).join(', ')} dans cette salle.</div>
                )}
              </div>
            </div>
            <div className="request-actions">
              <button className="button button-quiet" onClick={() => onSelect(reservation)} type="button">Détails</button>
              <button className="button button-outline-danger" onClick={() => onReject(reservation)} type="button"><X size={15} /> Refuser</button>
              <button className="button button-primary" onClick={() => onApprove(reservation)} type="button"><Check size={15} /> Accepter</button>
            </div>
          </article>
        )
      })}
    </div>
  )
}

function MyReservations({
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
      {reservations.map((reservation) => (
        <button className="mine-row" key={reservation.id} onClick={() => onSelect(reservation)} type="button">
          <span className="mine-date">
            <strong>{formatDate(new Date(reservation.starts_at), { day: '2-digit' })}</strong>
            {formatDate(new Date(reservation.starts_at), { month: 'short' })}
          </span>
          <span className="mine-info">
            <strong>{reservation.title}</strong>
            <span>{reservation.space_name} · {timeRange(reservation.starts_at, reservation.ends_at)}</span>
          </span>
          <StatusTag status={reservation.status} />
          <ChevronRight size={16} />
        </button>
      ))}
    </div>
  )
}

function SpaceManager({
  spaces,
  onChanged,
}: {
  spaces: Space[]
  onChanged: () => void
}) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [color, setColor] = useState('#d68155')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [editColor, setEditColor] = useState('#d68155')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function addSpace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await api.createSpace({ name, description, color })
      setName('')
      setDescription('')
      onChanged()
    } catch (saveError) {
      setError(messageFrom(saveError))
    } finally {
      setBusy(false)
    }
  }

  async function saveSpace(id: string) {
    setError('')
    setBusy(true)
    try {
      await api.updateSpace(id, { name: editName, description: editDescription, color: editColor })
      setEditingId(null)
      onChanged()
    } catch (saveError) {
      setError(messageFrom(saveError))
    } finally {
      setBusy(false)
    }
  }

  async function removeSpace(space: Space) {
    if (!window.confirm(`Supprimer « ${space.name} » ?`)) return
    setError('')
    try {
      await api.deleteSpace(space.id)
      onChanged()
    } catch (deleteError) {
      setError(messageFrom(deleteError))
    }
  }

  return (
    <div className="space-settings">
      <div className="settings-intro"><div className="settings-icon"><DoorOpen size={19} /></div><div><h3>Les espaces</h3><p>Ajoutez et gérez les salles disponibles à la réservation.</p></div></div>
      <div className="space-list">
        {spaces.map((space) => (
          <div className="space-setting-row" key={space.id}>
            {editingId === space.id ? (
              <div className="space-edit-form">
                <input aria-label="Nom de l’espace" value={editName} onChange={(event) => setEditName(event.target.value)} />
                <input aria-label="Description" value={editDescription} onChange={(event) => setEditDescription(event.target.value)} />
                <input aria-label="Couleur" type="color" value={editColor} onChange={(event) => setEditColor(event.target.value)} />
                <button className="icon-button" disabled={busy} onClick={() => void saveSpace(space.id)} type="button"><Check size={17} /></button>
                <button className="icon-button" onClick={() => setEditingId(null)} type="button"><X size={17} /></button>
              </div>
            ) : (
              <>
                <span className="space-color-dot" style={{ backgroundColor: space.color }} />
                <span className="space-setting-name">{space.name}</span>
                <span className="space-setting-description">{space.description}</span>
                <button className="icon-button" onClick={() => {
                  setEditingId(space.id)
                  setEditName(space.name)
                  setEditDescription(space.description)
                  setEditColor(space.color)
                }} aria-label={`Modifier ${space.name}`} type="button"><Settings2 size={16} /></button>
                <button className="icon-button icon-danger" onClick={() => void removeSpace(space)} aria-label={`Supprimer ${space.name}`} type="button"><XCircle size={16} /></button>
              </>
            )}
          </div>
        ))}
      </div>
      <form className="add-space-form" onSubmit={addSpace}>
        <div className="add-space-heading"><Plus size={16} /><strong>Ajouter un espace</strong></div>
        <div className="add-space-fields">
          <label>Nom<input value={name} onChange={(event) => setName(event.target.value)} minLength={2} required /></label>
          <label>Description<input value={description} onChange={(event) => setDescription(event.target.value)} /></label>
          <label>Couleur<input type="color" value={color} onChange={(event) => setColor(event.target.value)} /></label>
          <button className="button button-primary" disabled={busy} type="submit">Ajouter</button>
        </div>
      </form>
      {error && <p className="form-error">{error}</p>}
    </div>
  )
}

function MemberManager() {
  const [members, setMembers] = useState<Member[]>([])
  const [invitations, setInvitations] = useState<Invitation[]>([])
  const [inviteUrl, setInviteUrl] = useState('')
  const [inviteDetails, setInviteDetails] = useState<{ id: string; token: string } | null>(null)
  const [inviteEmail, setInviteEmail] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

  const loadManagementData = useCallback(async () => {
    const [nextMembers, nextInvitations] = await Promise.all([
      api.members(),
      api.invitations(),
    ])
    setMembers(nextMembers)
    setInvitations(nextInvitations)
  }, [])

  useEffect(() => {
    void Promise.resolve()
      .then(loadManagementData)
      .catch((loadError: unknown) => setError(messageFrom(loadError)))
      .finally(() => setLoading(false))
  }, [loadManagementData])

  async function createInvite() {
    setError('')
    setNotice('')
    setBusy(true)
    try {
      const created = await api.createInvitation()
      const url = new URL(window.location.href)
      url.searchParams.set('invite', created.token)
      setInviteDetails({ id: created.id, token: created.token })
      setInviteUrl(url.toString())
      setInviteEmail('')
      await loadManagementData()
      setNotice('Invitation créée. Copiez le lien ou envoyez-le par e-mail avant de quitter cette page.')
    } catch (createError) {
      setError(messageFrom(createError))
    } finally {
      setBusy(false)
    }
  }

  async function copyInvite() {
    if (!inviteUrl) return
    setError('')
    try {
      await navigator.clipboard.writeText(inviteUrl)
      setNotice('Lien copié dans le presse-papiers.')
    } catch (copyError) {
      setError(`Copie automatique impossible : ${messageFrom(copyError)} Sélectionnez le lien pour le copier manuellement.`)
    }
  }

  async function emailInvite() {
    if (!inviteDetails || !inviteEmail.trim()) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await api.emailInvitation(inviteDetails.id, inviteEmail.trim(), inviteDetails.token)
      setNotice('Invitation envoyée par e-mail.')
    } catch (sendError) {
      setError(messageFrom(sendError))
    } finally {
      setBusy(false)
    }
  }

  async function revokeInvite(invitation: Invitation) {
    if (!window.confirm('Révoquer cette invitation ?')) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await api.revokeInvitation(invitation.id)
      await loadManagementData()
      setNotice('Invitation révoquée.')
    } catch (revokeError) {
      setError(messageFrom(revokeError))
    } finally {
      setBusy(false)
    }
  }

  async function setMemberActive(member: Member, active: boolean) {
    const action = active ? 'réactiver' : 'désactiver'
    if (!window.confirm(`Voulez-vous ${action} le compte de ${member.name} ?`)) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await api.updateMember(member.id, active)
      await loadManagementData()
      setNotice(active
        ? 'Compte réactivé. Le membre devra se reconnecter.'
        : 'Compte désactivé. Les réservations sont conservées.')
    } catch (updateError) {
      setError(messageFrom(updateError))
    } finally {
      setBusy(false)
    }
  }

  const inviteStatus = (invitation: Invitation) => {
    if (invitation.redeemed_at) return 'Utilisée'
    if (invitation.revoked_at) return 'Révoquée'
    if (new Date(invitation.expires_at) <= new Date()) return 'Expirée'
    return 'En attente'
  }

  return (
    <div className="member-settings">
      <section className="member-section">
        <div className="settings-intro">
          <div className="settings-icon"><UsersRound size={19} /></div>
          <div><h3>Les membres</h3><p>Gérez l’accès au lieu sans supprimer l’historique des réservations.</p></div>
        </div>
        {loading
          ? <div className="calendar-loading">Chargement des membres…</div>
          : <div className="member-list">
              {members.map((member) => (
                <div className={`member-row ${member.active ? '' : 'member-inactive'}`} key={member.id}>
                  <span className="member-avatar">{member.name.trim().slice(0, 1).toUpperCase()}</span>
                  <span className="member-details"><strong>{member.name}</strong><small>{member.email}</small></span>
                  <span className={`member-role ${member.role}`}>{member.role === 'admin' ? 'Administrateur' : 'Membre'}</span>
                  <span className={`member-state ${member.active ? 'active' : 'inactive'}`}>{member.active ? 'Actif' : 'Désactivé'}</span>
                  {member.role === 'member' && (
                    <button
                      className={`button ${member.active ? 'button-outline-danger' : 'button-quiet'}`}
                      disabled={busy}
                      onClick={() => void setMemberActive(member, !member.active)}
                      type="button"
                    >
                      {member.active ? 'Désactiver' : <><RotateCcw size={14} /> Réactiver</>}
                    </button>
                  )}
                </div>
              ))}
            </div>}
      </section>

      <section className="member-section">
        <div className="settings-intro">
          <div className="settings-icon"><UserPlus size={19} /></div>
          <div><h3>Inviter un membre</h3><p>Les liens sont à usage unique et expirent après 7 jours.</p></div>
        </div>
        <button className="button button-primary" disabled={busy} onClick={() => void createInvite()} type="button">
          <Plus size={15} /> Créer une invitation
        </button>
        {inviteUrl && (
          <div className="invite-link-box">
            <label htmlFor="invite-link">Lien d’invitation · affiché uniquement ici</label>
            <div><input id="invite-link" readOnly value={inviteUrl} /><button className="button button-quiet" onClick={() => void copyInvite()} type="button"><Copy size={14} /> Copier</button></div>
            <label htmlFor="invite-email">Envoyer aussi à une adresse e-mail</label>
            <div><input autoComplete="email" id="invite-email" onChange={(event) => setInviteEmail(event.target.value)} placeholder="nom@organisation.fr" type="email" value={inviteEmail} /><button className="button button-quiet" disabled={busy || !inviteEmail.trim()} onClick={() => void emailInvite()} type="button"><ArrowRight size={14} /> Envoyer</button></div>
          </div>
        )}
        {invitations.length > 0 && (
          <div className="invitation-list">
            {invitations.map((invitation) => {
              const status = inviteStatus(invitation)
              const canRevoke = status === 'En attente'
              return (
                <div className="invitation-row" key={invitation.id}>
                  <span><strong>{status}</strong><small>Expire le {formatDate(new Date(invitation.expires_at), { day: 'numeric', month: 'short', year: 'numeric' })}</small></span>
                  {canRevoke && <button className="icon-button icon-danger" disabled={busy} onClick={() => void revokeInvite(invitation)} aria-label="Révoquer l’invitation" type="button"><XCircle size={16} /></button>}
                </div>
              )
            })}
          </div>
        )}
      </section>
      {notice && <p className="member-notice" role="status">{notice}</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  )
}

function BookingModal({
  mode,
  spaces,
  reservation,
  initialSlot,
  busy,
  onClose,
  onSave,
}: {
  mode: 'create' | 'edit' | 'move'
  spaces: Space[]
  reservation?: Reservation
  initialSlot?: BookingSlot
  busy: boolean
  onClose: () => void
  onSave: (body: Record<string, unknown>) => Promise<void>
}) {
  const defaultRange = defaultTimes()
  const [title, setTitle] = useState(reservation?.title ?? '')
  const [description, setDescription] = useState(reservation?.description ?? '')
  const [spaceId, setSpaceId] = useState(reservation?.space_id ?? spaces[0]?.id ?? '')
  const [startsAt, setStartsAt] = useState(reservation ? localDateTimeValue(new Date(reservation.starts_at)) : initialSlot?.startsAt ?? defaultRange.start)
  const [endsAt, setEndsAt] = useState(reservation ? localDateTimeValue(new Date(reservation.ends_at)) : initialSlot?.endsAt ?? defaultRange.end)
  const [frequency, setFrequency] = useState<RecurrenceFrequency>(
    reservation?.recurrence_frequency ?? (mode === 'move' && reservation?.series_id ? 'weekly' : 'none'),
  )
  const [weekdays, setWeekdays] = useState<number[]>(reservation?.recurrence_weekdays ?? [])
  const [untilDate, setUntilDate] = useState(reservation?.recurrence_until ?? '')
  const [scope, setScope] = useState<'one' | 'following' | 'series'>('one')
  const [recurrenceScope, setRecurrenceScope] = useState<'following' | 'series'>('series')
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    try {
      if (mode === 'create') {
        const recurrence = frequency === 'none'
          ? null
          : {
              frequency,
              ...(frequency === 'custom' ? { weekdays } : {}),
              until_date: untilDate,
            }
        await onSave({
          title,
          description,
          space_id: spaceId,
          starts_at: dateTimeToIso(startsAt),
          ends_at: dateTimeToIso(endsAt),
          recurrence,
        })
      } else if (mode === 'edit' && reservation) {
        await onSave({
          action: 'edit',
          scope: 'one',
          title,
          description,
          space_id: spaceId,
          starts_at: dateTimeToIso(startsAt),
          ends_at: dateTimeToIso(endsAt),
        })
      } else if (reservation) {
        await onSave({
          action: 'move',
          scope,
          space_id: spaceId,
          starts_at: dateTimeToIso(startsAt),
          ends_at: dateTimeToIso(endsAt),
        })
      }
    } catch (saveError) {
      setError(messageFrom(saveError))
    }
  }

  async function saveRecurrence() {
    if (!reservation || frequency === 'none') return
    setError('')
    try {
      await onSave({
        action: 'recurrence',
        scope: recurrenceScope,
        space_id: spaceId,
        starts_at: dateTimeToIso(startsAt),
        ends_at: dateTimeToIso(endsAt),
        recurrence: {
          frequency,
          ...(frequency === 'custom' ? { weekdays } : {}),
          until_date: untilDate,
        },
      })
    } catch (saveError) {
      setError(messageFrom(saveError))
    }
  }

  const titleText = mode === 'create' ? 'Nouvelle demande' : mode === 'edit' ? 'Modifier ma demande' : 'Modifier la réservation'
  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section aria-labelledby="booking-title" aria-modal="true" className="modal booking-modal" role="dialog">
        <div className="modal-top">
          <div><span className="eyebrow">AGENDA PARTAGÉ</span><h2 id="booking-title">{titleText}</h2></div>
          <button className="icon-button" aria-label="Fermer" onClick={onClose} type="button"><X size={19} /></button>
        </div>
        <form className="form-stack" onSubmit={submit}>
          <label>Titre de l’activité<input autoFocus maxLength={120} minLength={2} onChange={(event) => setTitle(event.target.value)} required value={title} /></label>
          <label>Description <span className="optional">(facultatif)</span><textarea maxLength={1000} onChange={(event) => setDescription(event.target.value)} rows={2} value={description} /></label>
          <label>Espace<select onChange={(event) => setSpaceId(event.target.value)} required value={spaceId}>{spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}</select></label>
          <div className="form-row">
            <label>Début<input onChange={(event) => setStartsAt(event.target.value)} required type="datetime-local" value={startsAt} /></label>
            <label>Fin<input onChange={(event) => setEndsAt(event.target.value)} required type="datetime-local" value={endsAt} /></label>
          </div>
          {mode === 'create' && (
            <>
              <label>Répétition
                <select onChange={(event) => setFrequency(event.target.value as RecurrenceFrequency)} value={frequency}>
                  <option value="none">Aucune</option>
                  <option value="weekly">Chaque semaine</option>
                  <option value="biweekly">Toutes les deux semaines</option>
                  <option value="custom">Jours personnalisés</option>
                </select>
              </label>
              {frequency === 'custom' && (
                <fieldset className="weekday-picker"><legend>Répéter le</legend>{weekDays.map((day, index) => (
                  <label key={day}><input checked={weekdays.includes(index)} onChange={(event) => setWeekdays(event.target.checked ? [...weekdays, index] : weekdays.filter((value) => value !== index))} type="checkbox" />{day}</label>
                ))}</fieldset>
              )}
              {frequency !== 'none' && <label>Répéter jusqu’au<input onChange={(event) => setUntilDate(event.target.value)} required type="date" value={untilDate} /></label>}
            </>
          )}
          {mode === 'move' && reservation?.series_id && (
            <>
              <label>Appliquer le déplacement à
                <select onChange={(event) => setScope(event.target.value as 'one' | 'following' | 'series')} value={scope}>
                  <option value="one">Cette occurrence uniquement</option>
                  <option value="following">Cette occurrence et les suivantes</option>
                  <option value="series">Toute la série</option>
                </select>
              </label>
              <div className="recurrence-editor">
                <div className="recurrence-editor-heading"><strong>Modifier la répétition</strong><span>Conservez les exceptions déjà déplacées.</span></div>
                <label>Répétition
                  <select onChange={(event) => setFrequency(event.target.value as RecurrenceFrequency)} value={frequency === 'none' ? 'weekly' : frequency}>
                    <option value="weekly">Chaque semaine</option>
                    <option value="biweekly">Toutes les deux semaines</option>
                    <option value="custom">Jours personnalisés</option>
                  </select>
                </label>
                {frequency === 'custom' && (
                  <fieldset className="weekday-picker"><legend>Répéter le</legend>{weekDays.map((day, index) => (
                    <label key={day}><input checked={weekdays.includes(index)} onChange={(event) => setWeekdays(event.target.checked ? [...weekdays, index] : weekdays.filter((value) => value !== index))} type="checkbox" />{day}</label>
                  ))}</fieldset>
                )}
                <div className="form-row">
                  <label>Modifier à partir du
                    <select onChange={(event) => setRecurrenceScope(event.target.value as 'following' | 'series')} value={recurrenceScope}>
                      <option value="following">Cette occurrence et les suivantes</option>
                      <option value="series">Toute la série</option>
                    </select>
                  </label>
                  <label>Répéter jusqu’au<input onChange={(event) => setUntilDate(event.target.value)} required type="date" value={untilDate} /></label>
                </div>
                <button className="button button-quiet" disabled={busy || !untilDate || (frequency === 'custom' && weekdays.length === 0)} onClick={() => void saveRecurrence()} type="button">Appliquer la répétition</button>
              </div>
            </>
          )}
          {mode === 'create' && <p className="request-hint"><CircleHelp size={15} /> Votre demande sera visible dans l’agenda après sa création.</p>}
          {mode === 'move' && reservation?.series_id && <p className="request-hint"><CircleHelp size={15} /> Les occurrences déplacées manuellement resteront des exceptions lors des prochaines modifications.</p>}
          {error && <p className="form-error" role="alert">{error}</p>}
          <div className="modal-actions">
            <button className="button button-quiet" onClick={onClose} type="button">Annuler</button>
            <button className="button button-primary" disabled={busy || spaces.length === 0} type="submit">
              {busy ? 'Enregistrement…' : mode === 'create' ? 'Envoyer la demande' : 'Enregistrer'}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}

function ReservationDetails({
  reservation,
  user,
  busy,
  onClose,
  onAction,
  onEdit,
  onMove,
}: {
  reservation: Reservation
  user: User
  busy: boolean
  onClose: () => void
  onAction: (action: 'approve' | 'reject' | 'cancel', scope: 'one' | 'following' | 'series', reason?: string) => Promise<void>
  onEdit: () => void
  onMove: () => void
}) {
  const [scope, setScope] = useState<'one' | 'following' | 'series'>('one')
  const [reason, setReason] = useState('')
  const isAdmin = user.role === 'admin'
  const isOwner = user.id === reservation.user_id
  const canEdit = reservation.status === 'pending' && (isAdmin || isOwner)
  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section aria-labelledby="detail-title" aria-modal="true" className="modal detail-modal" role="dialog">
        <div className="detail-colorbar" style={{ backgroundColor: reservation.space_color }} />
        <div className="modal-top">
          <div><StatusTag status={reservation.status} /><h2 id="detail-title">{reservation.title}</h2></div>
          <button className="icon-button" aria-label="Fermer" onClick={onClose} type="button"><X size={19} /></button>
        </div>
        <div className="detail-meta">
          <div><CalendarDays size={17} /><span>{formatDate(new Date(reservation.starts_at), { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</span></div>
          <div><Clock3 size={17} /><span>{timeRange(reservation.starts_at, reservation.ends_at)}</span></div>
          <div><DoorOpen size={17} /><span>{reservation.space_name}</span></div>
          <div><UserRound size={17} /><span>Organisé par {reservation.organizer}</span></div>
        </div>
        {reservation.description && <p className="detail-description">{reservation.description}</p>}
        {reservation.rejection_reason && <p className="rejection-note"><strong>Motif du refus :</strong> {reservation.rejection_reason}</p>}
        {reservation.series_id && <p className="series-note"><CalendarDays size={15} /> Occurrence {reservation.occurrence_index + 1} d’une série{reservation.is_exception ? ' · modifiée' : ''}</p>}
        {reservation.status === 'pending' && isAdmin && (
          <label className="detail-reason">Motif de refus <span className="optional">(facultatif)</span>
            <input maxLength={500} onChange={(event) => setReason(event.target.value)} placeholder="Précisez votre décision…" value={reason} />
          </label>
        )}
        {reservation.series_id && isAdmin && (
          <label className="scope-label">Pour les actions sur cette demande
            <select onChange={(event) => setScope(event.target.value as 'one' | 'following' | 'series')} value={scope}>
              <option value="one">Cette occurrence uniquement</option>
              <option value="following">Cette occurrence et les suivantes</option>
              <option value="series">Toute la série</option>
            </select>
          </label>
        )}
        <div className="detail-actions">
          {canEdit && isOwner && !isAdmin && <button className="button button-quiet" onClick={onEdit} type="button">Modifier</button>}
          {canEdit && isAdmin && <button className="button button-quiet" onClick={onMove} type="button">Déplacer</button>}
          {isAdmin && reservation.status === 'pending' && (
            <>
              <button className="button button-outline-danger" disabled={busy} onClick={() => void onAction('reject', scope, reason)} type="button"><X size={15} /> Refuser</button>
              <button className="button button-primary" disabled={busy} onClick={() => void onAction('approve', scope)} type="button"><Check size={15} /> Accepter</button>
            </>
          )}
          {canEdit && isOwner && !isAdmin && <button className="button button-outline-danger" disabled={busy} onClick={() => void onAction('cancel', 'one')} type="button">Annuler la demande</button>}
          {isAdmin && reservation.status !== 'cancelled' && <button className="button button-outline-danger" disabled={busy} onClick={() => void onAction('cancel', scope)} type="button"><X size={15} /> Annuler</button>}
        </div>
      </section>
    </div>
  )
}

function App() {
  const [user, setUser] = useState<User | null>(null)
  const [sessionReady, setSessionReady] = useState(false)
  const [page, setPage] = useState<Page>('agenda')
  const [calendarView, setCalendarView] = useState<CalendarView>('week')
  const [anchorDate, setAnchorDate] = useState(new Date())
  const [todayKey] = useState(() => dateKey(new Date()))
  const [spaces, setSpaces] = useState<Space[]>([])
  const [reservations, setReservations] = useState<Reservation[]>([])
  const [requests, setRequests] = useState<Reservation[]>([])
  const [myReservations, setMyReservations] = useState<Reservation[]>([])
  const [spaceFilter, setSpaceFilter] = useState('all')
  const [selectedReservation, setSelectedReservation] = useState<Reservation | null>(null)
  const [bookingMode, setBookingMode] = useState<'create' | 'edit' | 'move' | null>(null)
  const [bookingReservation, setBookingReservation] = useState<Reservation | undefined>()
  const [bookingSlot, setBookingSlot] = useState<BookingSlot | undefined>()
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [mobileNavOpen, setMobileNavOpen] = useState(false)

  useEffect(() => {
    api.session().then((session) => setUser(session.user)).catch((error: unknown) => setNotice(messageFrom(error))).finally(() => setSessionReady(true))
  }, [])

  const loadData = useCallback(async () => {
    if (!user) return
    const range = getRange(anchorDate, calendarView)
    try {
      const [nextSpaces, nextReservations, nextRequests, nextMine] = await Promise.all([
        api.spaces(),
        api.reservations(range.start, range.end),
        user.role === 'admin' && page === 'requests' ? api.requests() : Promise.resolve([]),
        page === 'mine' ? api.myReservations() : Promise.resolve([]),
      ])
      setSpaces(nextSpaces)
      setReservations(nextReservations)
      setRequests(nextRequests)
      setMyReservations(nextMine)
    } catch (error) {
      setNotice(messageFrom(error))
    } finally {
      setLoading(false)
    }
  }, [anchorDate, calendarView, page, user])

  useEffect(() => {
    let active = true
    void Promise.resolve().then(() => {
      if (active) void loadData()
    })
    return () => { active = false }
  }, [loadData])

  const filteredReservations = useMemo(
    () => reservations.filter((reservation) => spaceFilter === 'all' || reservation.space_id === spaceFilter),
    [reservations, spaceFilter],
  )

  function openBooking(mode: 'create' | 'edit' | 'move', reservation?: Reservation, slot?: BookingSlot) {
    setBookingMode(mode)
    setBookingReservation(reservation)
    setBookingSlot(mode === 'create' ? slot : undefined)
    setSelectedReservation(null)
  }

  async function saveBooking(body: Record<string, unknown>) {
    setBusy(true)
    try {
      if (bookingMode === 'create') {
        const result = await api.createReservation(body)
        const baseNotice = result.conflicts.length > 0
          ? `Demande envoyée. Attention : ${result.conflicts.length} réservation(s) se chevauchent dans cette salle.`
          : 'Votre demande a bien été envoyée.'
        setNotice(`${baseNotice}${result.email_warnings.length > 0 ? ` ${result.email_warnings[0]}` : ''}`)
      } else if (bookingReservation) {
        const result = await updateWithConflictConfirmation(bookingReservation.id, body)
        const baseNotice = body.action === 'recurrence'
          ? 'La répétition a été modifiée.'
          : bookingMode === 'edit' ? 'Votre demande a été modifiée.' : 'La réservation a été déplacée.'
        setNotice(`${baseNotice}${result.email_warnings.length > 0 ? ` ${result.email_warnings[0]}` : ''}`)
      }
      setBookingMode(null)
      setSelectedReservation(null)
      setBookingSlot(undefined)
      await loadData()
    } finally {
      setBusy(false)
    }
  }

  async function updateWithConflictConfirmation(
    id: string,
    body: Record<string, unknown>,
  ) {
    try {
      return await api.updateReservation(id, body)
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409 || error.conflicts.length === 0) throw error
      const approved = window.confirm(`${error.message} Voulez-vous continuer malgré le chevauchement ?`)
      if (!approved) throw new Error('Modification annulée.')
      return api.updateReservation(id, { ...body, allow_conflicts: true })
    }
  }

  async function reservationAction(
    reservation: Reservation,
    action: 'approve' | 'reject' | 'cancel',
    scope: 'one' | 'following' | 'series',
    reason = '',
  ) {
    if (action === 'cancel' && !window.confirm('Annuler cette réservation ?')) return
    setBusy(true)
    try {
      const result = await updateWithConflictConfirmation(reservation.id, {
        action,
        scope,
        rejection_reason: reason,
      })
      const baseNotice = action === 'approve' ? 'La demande a été acceptée.' : action === 'reject' ? 'La demande a été refusée.' : 'La réservation a été annulée.'
      setNotice(`${baseNotice}${result.email_warnings.length > 0 ? ` ${result.email_warnings[0]}` : ''}`)
      setSelectedReservation(null)
      await loadData()
    } catch (error) {
      if (messageFrom(error) !== 'Modification annulée.') setNotice(messageFrom(error))
    } finally {
      setBusy(false)
    }
  }

  async function quickAction(reservation: Reservation, action: 'approve' | 'reject') {
    let reason = ''
    if (action === 'reject') {
      const answer = window.prompt('Motif du refus (facultatif) :')
      if (answer === null) return
      reason = answer
    }
    await reservationAction(reservation, action, reservation.series_id ? 'series' : 'one', reason)
  }

  async function logout() {
    try {
      await api.logout()
      setUser(null)
      setPage('agenda')
    } catch (error) {
      setNotice(messageFrom(error))
    }
  }

  if (!sessionReady) {
    return <div className="loading-screen"><span className="loading-mark"><CalendarDays size={19} /></span><span>Créneau</span></div>
  }
  if (!user) {
    return <AuthScreen onAuthenticated={setUser} />
  }

  const navItems: { id: Page; label: string; icon: typeof CalendarDays; adminOnly?: boolean }[] = [
    { id: 'agenda', label: 'Agenda partagé', icon: CalendarDays },
    { id: 'mine', label: 'Mes demandes', icon: UserRound },
    { id: 'requests', label: 'À valider', icon: Check, adminOnly: true },
    { id: 'admin', label: 'Administration', icon: Settings2, adminOnly: true },
  ]
  const visibleNavItems = navItems.filter((item) => !item.adminOnly || user.role === 'admin')
  const pendingCount = requests.length

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNavOpen ? 'sidebar-open' : ''}`}>
        <div className="sidebar-brand">
          <span className="brand-mark"><CalendarDays size={18} /></span>
          <span>créneau</span>
          <button className="mobile-nav-close icon-button" onClick={() => setMobileNavOpen(false)} aria-label="Fermer le menu" type="button"><X size={18} /></button>
        </div>
        <div className="sidebar-place"><span className="place-avatar">L</span><span><strong>Le lieu</strong><small>Agenda partagé</small></span><ChevronDown size={15} /></div>
        <div className="sidebar-section-label">ESPACE COMMUN</div>
        <nav className="side-nav">
          {visibleNavItems.map(({ id, label, icon: Icon }) => (
            <button className={`nav-item ${page === id ? 'nav-active' : ''}`} key={id} onClick={() => { setPage(id); setMobileNavOpen(false) }} type="button">
              <Icon size={17} strokeWidth={1.8} /><span>{label}</span>
              {id === 'requests' && pendingCount > 0 && <span className="nav-count">{pendingCount}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-spaces">
          <div className="sidebar-section-label">LES ESPACES <button onClick={() => setPage(user.role === 'admin' ? 'admin' : 'agenda')} aria-label="Voir les espaces" type="button"><Plus size={14} /></button></div>
          {spaces.map((space) => (
            <button className="sidebar-space" key={space.id} onClick={() => { setSpaceFilter(space.id); setPage('agenda'); setMobileNavOpen(false) }} type="button">
              <span className="space-color-dot" style={{ backgroundColor: space.color }} />{space.name}
            </button>
          ))}
        </div>
        <div className="sidebar-bottom">
          <div className="sidebar-help"><CircleHelp size={16} /><span>Besoin d’aide ?</span><ArrowRight size={14} /></div>
          <button className="profile-button" onClick={() => void logout()} type="button">
            <span className="profile-avatar">{user.name.trim().slice(0, 1).toUpperCase()}</span>
            <span className="profile-copy"><strong>{user.name}</strong><small>{user.role === 'admin' ? 'Administrateur' : 'Membre'}</small></span>
            <LogOut size={15} />
          </button>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <button className="mobile-menu icon-button" onClick={() => setMobileNavOpen(true)} aria-label="Ouvrir le menu" type="button"><Menu size={19} /></button>
          <div className="breadcrumbs"><span>Le lieu</span><ChevronRight size={14} /><strong>{navItems.find((item) => item.id === page)?.label}</strong></div>
          <div className="topbar-right">
            <span className="today-label">{formatDate(new Date(), { weekday: 'long', day: 'numeric', month: 'long' })}</span>
            <span className="topbar-avatar">{user.name.trim().slice(0, 1).toUpperCase()}</span>
          </div>
        </header>

        <div className="content-area">
          {notice && <div className="notice-banner" role="status">{notice}<button onClick={() => setNotice('')} aria-label="Fermer" type="button"><X size={15} /></button></div>}
          {page === 'agenda' && (
            <>
              <section className="page-heading agenda-heading">
                <div><span className="eyebrow"><span className="live-dot" /> LA VIE DU LIEU</span><h1>Agenda partagé</h1><p>Les activités et les envies de chacun, au même endroit.</p></div>
                <button className="button button-primary new-request-button" onClick={() => openBooking('create')} type="button"><Plus size={17} /> Nouvelle demande</button>
              </section>
              <section className="calendar-panel">
                <div className="calendar-toolbar">
                  <div className="calendar-period-controls">
                    <button className="icon-button period-arrow" onClick={() => setAnchorDate(periodMove(anchorDate, calendarView, -1))} aria-label="Période précédente" type="button"><ChevronLeft size={17} /></button>
                    <button className="icon-button period-arrow" onClick={() => setAnchorDate(periodMove(anchorDate, calendarView, 1))} aria-label="Période suivante" type="button"><ChevronRight size={17} /></button>
                    <button className="button button-today" onClick={() => setAnchorDate(new Date())} type="button">Aujourd’hui</button>
                    <h2>{getPeriodLabel(anchorDate, calendarView)}</h2>
                  </div>
                  <div className="calendar-controls">
                    <label className="space-filter"><SlidersHorizontal size={15} /><select aria-label="Filtrer par espace" onChange={(event) => setSpaceFilter(event.target.value)} value={spaceFilter}><option value="all">Tous les espaces</option>{spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}</select><ChevronDown size={13} /></label>
                    <div className="view-switcher" role="group" aria-label="Affichage de l’agenda">
                      {(['day', 'week', 'month', 'list'] as CalendarView[]).map((view) => <button className={calendarView === view ? 'selected' : ''} key={view} onClick={() => setCalendarView(view)} type="button">{view === 'day' ? 'Jour' : view === 'week' ? 'Semaine' : view === 'month' ? 'Mois' : 'Liste'}</button>)}
                    </div>
                  </div>
                </div>
                {loading ? <div className="calendar-loading">Mise à jour de l’agenda…</div> : calendarView === 'week' || calendarView === 'day'
                  ? <TimeGridCalendar anchor={anchorDate} onCreate={(slot) => openBooking('create', undefined, slot)} onSelect={setSelectedReservation} reservations={filteredReservations} todayKey={todayKey} view={calendarView} />
                  : calendarView === 'month'
                    ? <MonthCalendar anchor={anchorDate} onCreate={(slot) => openBooking('create', undefined, slot)} onSelect={setSelectedReservation} reservations={filteredReservations} todayKey={todayKey} />
                    : <AgendaList reservations={filteredReservations} onSelect={setSelectedReservation} />}
              </section>
              <div className="bottom-note"><UsersRound size={15} /><span>Les demandes en attente sont visibles par tous les membres du lieu.</span><button onClick={() => setPage('mine')} type="button">Voir mes demandes <ArrowRight size={14} /></button></div>
            </>
          )}

          {page === 'requests' && user.role === 'admin' && (
            <>
              <section className="page-heading"><div><span className="eyebrow">CÔTÉ ADMINISTRATION</span><h1>À valider<span className="heading-count">{requests.length}</span></h1><p>Les demandes en attente de votre décision.</p></div></section>
              <section className="requests-panel">
                {loading ? <div className="calendar-loading">Recherche des demandes…</div> : <RequestBoard events={reservations} onApprove={(reservation) => void quickAction(reservation, 'approve')} onReject={(reservation) => void quickAction(reservation, 'reject')} onSelect={setSelectedReservation} requests={requests} />}
              </section>
            </>
          )}

          {page === 'mine' && (
            <>
              <section className="page-heading"><div><span className="eyebrow">VOTRE ACTIVITÉ</span><h1>Mes demandes</h1><p>Retrouvez le suivi de vos propositions et réservations.</p></div><button className="button button-primary" onClick={() => openBooking('create')} type="button"><Plus size={17} /> Nouvelle demande</button></section>
              <section className="mine-panel">{loading ? <div className="calendar-loading">Chargement…</div> : <MyReservations onSelect={setSelectedReservation} reservations={myReservations} />}</section>
            </>
          )}

          {page === 'admin' && user.role === 'admin' && (
            <>
              <section className="page-heading"><div><span className="eyebrow">CONFIGURATION DU LIEU</span><h1>Administration</h1><p>Gérez les espaces et les accès à l’agenda partagé.</p></div></section>
              <div className="settings-stack">
                <section className="settings-panel"><MemberManager /></section>
                <section className="settings-panel"><SpaceManager onChanged={() => void loadData()} spaces={spaces} /></section>
              </div>
            </>
          )}
        </div>
        <footer className="app-footer"><span>Créneau <span>·</span> Le lieu en commun</span><span>Fait pour se retrouver.</span></footer>
      </main>

      {selectedReservation && (
        <ReservationDetails
          busy={busy}
          onAction={(action, scope, reason) => reservationAction(selectedReservation, action, scope, reason)}
          onClose={() => setSelectedReservation(null)}
          onEdit={() => openBooking('edit', selectedReservation)}
          onMove={() => openBooking('move', selectedReservation)}
          reservation={selectedReservation}
          user={user}
        />
      )}
      {bookingMode && (
        <BookingModal
          busy={busy}
          initialSlot={bookingSlot}
          key={`${bookingMode}-${bookingReservation?.id ?? bookingSlot?.startsAt ?? 'new'}`}
          mode={bookingMode}
          onClose={() => setBookingMode(null)}
          onSave={saveBooking}
          reservation={bookingReservation}
          spaces={spaces}
        />
      )}
      {mobileNavOpen && <button className="mobile-backdrop" aria-label="Fermer le menu" onClick={() => setMobileNavOpen(false)} type="button" />}
    </div>
  )
}

export default App
