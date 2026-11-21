import { ArrowRight, ChevronDown, ChevronLeft, ChevronRight, Plus, SlidersHorizontal, UsersRound } from 'lucide-react'
import { Loading, PageHeading } from '../../../core/ui'
import type { CalendarView, Reservation, Space } from '../types'
import { AgendaList } from './AgendaList'
import { MonthCalendar } from './MonthCalendar'
import { movePeriod, periodLabel, type BookingSlot } from './model'
import { TimeGridCalendar } from './TimeGridCalendar'
import './calendar.css'

const VIEW_LABELS: Record<CalendarView, string> = { day: 'Jour', week: 'Semaine', month: 'Mois', list: 'Liste' }

export type AgendaState = {
  anchor: Date
  view: CalendarView
  /** A space id, or 'all'. */
  spaceFilter: string
}

export function AgendaPage({
  state,
  onStateChange,
  spaces,
  reservations,
  loading,
  onSelect,
  onCreate,
  onShowMine,
}: {
  state: AgendaState
  onStateChange: (next: AgendaState) => void
  spaces: Space[]
  reservations: Reservation[]
  loading: boolean
  onSelect: (reservation: Reservation) => void
  onCreate: (slot?: BookingSlot) => void
  onShowMine: () => void
}) {
  const { anchor, view, spaceFilter } = state
  const visible = spaceFilter === 'all' ? reservations : reservations.filter((item) => item.space_id === spaceFilter)
  const update = (patch: Partial<AgendaState>) => onStateChange({ ...state, ...patch })

  return (
    <>
      <PageHeading
        className="agenda-heading"
        eyebrow={<><span className="live-dot" /> LA VIE DU LIEU</>}
        text="Les activités et les envies de chacun, au même endroit."
        title="Agenda partagé"
      >
        <button className="button button-primary new-request-button" onClick={() => onCreate()} type="button"><Plus size={17} /> Nouvelle demande</button>
      </PageHeading>
      <section className="calendar-panel">
        <div className="calendar-toolbar">
          <div className="calendar-period-controls">
            <button className="icon-button period-arrow" onClick={() => update({ anchor: movePeriod(anchor, view, -1) })} aria-label="Période précédente" type="button"><ChevronLeft size={17} /></button>
            <button className="icon-button period-arrow" onClick={() => update({ anchor: movePeriod(anchor, view, 1) })} aria-label="Période suivante" type="button"><ChevronRight size={17} /></button>
            <button className="button button-today" onClick={() => update({ anchor: new Date() })} type="button">Aujourd’hui</button>
            <h2>{periodLabel(anchor, view)}</h2>
          </div>
          <div className="calendar-controls">
            <label className="space-filter">
              <SlidersHorizontal size={15} />
              <select aria-label="Filtrer par espace" onChange={(event) => update({ spaceFilter: event.target.value })} value={spaceFilter}>
                <option value="all">Tous les espaces</option>
                {spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
              </select>
              <ChevronDown size={13} />
            </label>
            <div className="view-switcher" role="group" aria-label="Affichage de l’agenda">
              {(Object.keys(VIEW_LABELS) as CalendarView[]).map((option) => (
                <button className={view === option ? 'selected' : ''} key={option} onClick={() => update({ view: option })} type="button">{VIEW_LABELS[option]}</button>
              ))}
            </div>
          </div>
        </div>
        {loading
          ? <Loading label="Mise à jour de l’agenda…" />
          : view === 'day' || view === 'week'
            ? <TimeGridCalendar anchor={anchor} onCreate={onCreate} onSelect={onSelect} reservations={visible} view={view} />
            : view === 'month'
              ? <MonthCalendar anchor={anchor} onCreate={onCreate} onSelect={onSelect} reservations={visible} />
              : <AgendaList reservations={visible} onSelect={onSelect} />}
      </section>
      <div className="bottom-note">
        <UsersRound size={15} />
        <span>Les demandes en attente sont visibles par tous les membres du lieu.</span>
        <button onClick={onShowMine} type="button">Voir mes demandes <ArrowRight size={14} /></button>
      </div>
    </>
  )
}
