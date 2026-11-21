import { useMemo, useState } from 'react'
import { CalendarDays, Check, Plus, Settings2, UserRound } from 'lucide-react'
import { messageFrom } from '../../core/api'
import { AppShell, type NavItem } from '../../core/AppShell'
import { MemberManager } from '../../core/MemberManager'
import { useSession } from '../../core/session'
import { Loading, PageHeading } from '../../core/ui'
import { creneauApi, overlapsOf } from './api'
import { BookingModal } from './BookingModal'
import { AgendaPage, type AgendaState } from './calendar/AgendaPage'
import { visibleRange, type BookingSlot } from './calendar/model'
import { MyReservations } from './MyReservations'
import { RequestBoard } from './RequestBoard'
import { ReservationDetails } from './ReservationDetails'
import { SpaceManager } from './SpaceManager'
import type { Page, Reservation, ReservationResult, Scope } from './types'
import { useCreneauData } from './useCreneauData'
import './creneau.css'

type Booking = { reservation?: Reservation; slot?: BookingSlot }

const withWarnings = (message: string, result: ReservationResult) =>
  result.email_warnings.length > 0 ? `${message} ${result.email_warnings[0]}` : message

/**
 * Sends a change; if the server reports overlaps, asks before resending with
 * `allow_conflicts`. Resolves to null when the user backs out.
 */
async function confirmingOverlaps(send: (allowConflicts: boolean) => Promise<ReservationResult>) {
  try {
    return await send(false)
  } catch (error) {
    if (overlapsOf(error).length === 0) throw error
    if (!window.confirm(`${messageFrom(error)} Voulez-vous continuer malgré le chevauchement ?`)) return null
    return send(true)
  }
}

export function CreneauApp() {
  const { isAdmin } = useSession()
  const [page, setPage] = useState<Page>('agenda')
  const [agenda, setAgenda] = useState<AgendaState>(() => ({ anchor: new Date(), view: 'week', spaceFilter: 'all' }))
  const range = useMemo(() => visibleRange(agenda.anchor, agenda.view), [agenda.anchor, agenda.view])
  const data = useCreneauData({ isAdmin, page, ...range })
  const [selected, setSelected] = useState<Reservation | null>(null)
  const [booking, setBooking] = useState<Booking | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')

  /** Runs a reservation change, then reports and refreshes. Returns false if it failed. */
  async function perform(action: () => Promise<ReservationResult | null>, message: (result: ReservationResult) => string) {
    setBusy(true)
    try {
      const result = await action()
      if (result) {
        setNotice(withWarnings(message(result), result))
        setSelected(null)
        setBooking(null)
        data.refresh()
      }
    } finally {
      setBusy(false)
    }
  }

  /** For buttons outside a form: errors go to the notice banner. */
  const performFromButton: typeof perform = (action, message) =>
    perform(action, message).catch((error: unknown) => setNotice(messageFrom(error)))

  function openBooking(next: Booking) {
    setSelected(null)
    setBooking(next)
  }

  const approve = (reservation: Reservation, scope: Scope) =>
    performFromButton(
      () => confirmingOverlaps((allow) => creneauApi.approve(reservation.id, { scope, allow_conflicts: allow })),
      () => 'La demande a été acceptée.',
    )
  const reject = (reservation: Reservation, scope: Scope, reason: string) =>
    performFromButton(() => creneauApi.reject(reservation.id, { scope, reason }), () => 'La demande a été refusée.')
  const cancel = (reservation: Reservation, scope: Scope) => {
    if (!window.confirm('Annuler cette réservation ?')) return
    void performFromButton(() => creneauApi.cancel(reservation.id, { scope }), () => 'La réservation a été annulée.')
  }

  function quickReject(reservation: Reservation) {
    const reason = window.prompt('Motif du refus (facultatif) :')
    if (reason !== null) void reject(reservation, reservation.series_id ? 'series' : 'one', reason)
  }

  const nav: NavItem<Page>[] = [
    { id: 'agenda', label: 'Agenda partagé', icon: CalendarDays },
    { id: 'mine', label: 'Mes demandes', icon: UserRound },
    ...(isAdmin
      ? [
          { id: 'requests' as const, label: 'À valider', icon: Check, badge: data.pending.length },
          { id: 'admin' as const, label: 'Administration', icon: Settings2 },
        ]
      : []),
  ]

  const spacesList = (closeMenu: () => void) => (
    <div className="sidebar-spaces">
      <div className="sidebar-section-label">
        LES ESPACES
        <button onClick={() => setPage(isAdmin ? 'admin' : 'agenda')} aria-label="Voir les espaces" type="button"><Plus size={14} /></button>
      </div>
      {data.spaces.map((space) => (
        <button
          className="sidebar-space"
          key={space.id}
          onClick={() => { setAgenda({ ...agenda, spaceFilter: space.id }); setPage('agenda'); closeMenu() }}
          type="button"
        >
          <span className="space-color-dot" style={{ backgroundColor: space.color }} />{space.name}
        </button>
      ))}
    </div>
  )

  const overlays = (
    <>
      {selected && (
        <ReservationDetails
          busy={busy}
          onClose={() => setSelected(null)}
          reservation={selected}
          actions={{
            onEdit: () => openBooking({ reservation: selected }),
            onApprove: (scope) => void approve(selected, scope),
            onReject: (scope, reason) => void reject(selected, scope, reason),
            onCancel: (scope) => cancel(selected, scope),
          }}
        />
      )}
      {booking && (
        <BookingModal
          busy={busy}
          initialSlot={booking.slot}
          isAdmin={isAdmin}
          key={booking.reservation?.id ?? booking.slot?.startsAt ?? 'new'}
          onClose={() => setBooking(null)}
          onCreate={(body) => perform(
            () => creneauApi.create(body),
            (result) => result.conflicts.length > 0
              ? `Demande envoyée. Attention : ${result.conflicts.length} réservation(s) se chevauchent dans cette salle.`
              : 'Votre demande a bien été envoyée.',
          )}
          onEdit={(body) => perform(
            () => confirmingOverlaps((allow) => creneauApi.edit(booking.reservation!.id, { ...body, allow_conflicts: allow })),
            () => (isAdmin ? 'La réservation a été modifiée.' : 'Votre demande a été modifiée.'),
          )}
          onChangeRecurrence={(body) => perform(
            () => confirmingOverlaps((allow) => creneauApi.changeRecurrence(booking.reservation!.id, { ...body, allow_conflicts: allow })),
            () => 'La répétition a été modifiée.',
          )}
          reservation={booking.reservation}
          spaces={data.spaces}
        />
      )}
    </>
  )

  return (
    <AppShell
      active={page}
      nav={nav}
      notice={notice || data.error}
      onDismissNotice={() => setNotice('')}
      onNavigate={setPage}
      onNotice={setNotice}
      overlays={overlays}
      sidebarExtra={spacesList}
    >
      {page === 'agenda' && (
        <AgendaPage
          loading={data.loading}
          onCreate={(slot) => openBooking({ slot })}
          onSelect={setSelected}
          onShowMine={() => setPage('mine')}
          onStateChange={setAgenda}
          reservations={data.agenda}
          spaces={data.spaces}
          state={agenda}
        />
      )}

      {page === 'requests' && isAdmin && (
        <>
          <PageHeading eyebrow="CÔTÉ ADMINISTRATION" text="Les demandes en attente de votre décision." title={<>À valider<span className="heading-count">{data.pending.length}</span></>} />
          <section className="requests-panel">
            {data.loading ? <Loading label="Recherche des demandes…" /> : (
              <RequestBoard
                activeAround={data.aroundPending}
                onApprove={(reservation) => void approve(reservation, reservation.series_id ? 'series' : 'one')}
                onReject={quickReject}
                onSelect={setSelected}
                requests={data.pending}
              />
            )}
          </section>
        </>
      )}

      {page === 'mine' && (
        <>
          <PageHeading eyebrow="VOTRE ACTIVITÉ" text="Retrouvez le suivi de vos propositions et réservations." title="Mes demandes">
            <button className="button button-primary" onClick={() => openBooking({})} type="button"><Plus size={17} /> Nouvelle demande</button>
          </PageHeading>
          <section className="mine-panel">
            {data.loading ? <Loading label="Chargement…" /> : <MyReservations onSelect={setSelected} reservations={data.mine} />}
          </section>
        </>
      )}

      {page === 'admin' && isAdmin && (
        <>
          <PageHeading eyebrow="CONFIGURATION DU LIEU" text="Gérez les espaces et les accès à l’agenda partagé." title="Administration" />
          <div className="settings-stack">
            <section className="settings-panel"><MemberManager /></section>
            <section className="settings-panel"><SpaceManager onChanged={data.refresh} spaces={data.spaces} /></section>
          </div>
        </>
      )}
    </AppShell>
  )
}
