import { useState, type ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { ArrowRight, CalendarDays, ChevronDown, ChevronRight, CircleHelp, Menu, Settings, X } from 'lucide-react'
import { AccountDialog } from './AccountDialog'
import { initial, roleLabel } from './accounts'
import { messageFrom } from './api'
import { formatDate } from './format'
import { useSession } from './session'
import { useToday } from './useToday'
import './AppShell.css'

export type NavItem<Id extends string> = {
  id: Id
  label: string
  icon: LucideIcon
  badge?: number
}

/**
 * The place's chrome: sidebar, top bar, notices, footer. An app supplies its
 * navigation and optional sidebar content; account handling stays here.
 */
export function AppShell<Id extends string>({
  nav,
  active,
  onNavigate,
  sidebarExtra,
  notice,
  onDismissNotice,
  onNotice,
  overlays,
  children,
}: {
  nav: NavItem<Id>[]
  active: Id
  onNavigate: (id: Id) => void
  /** Receives a callback that closes the mobile menu. */
  sidebarExtra?: (closeMenu: () => void) => ReactNode
  notice: string
  onDismissNotice: () => void
  onNotice: (message: string) => void
  /** Dialogs rendered above the page. */
  overlays?: ReactNode
  children: ReactNode
}) {
  const { user, logout } = useSession()
  const [menuOpen, setMenuOpen] = useState(false)
  const [accountOpen, setAccountOpen] = useState(false)
  const today = useToday()
  const closeMenu = () => setMenuOpen(false)

  async function signOut() {
    try {
      await logout()
    } catch (error) {
      onNotice(messageFrom(error))
    }
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${menuOpen ? 'sidebar-open' : ''}`}>
        <div className="sidebar-brand">
          <span className="brand-mark"><CalendarDays size={18} /></span>
          <span>créneau</span>
          <button className="mobile-nav-close icon-button" onClick={closeMenu} aria-label="Fermer le menu" type="button"><X size={18} /></button>
        </div>
        <div className="sidebar-place"><span className="place-avatar">L</span><span><strong>Le lieu</strong><small>Agenda partagé</small></span><ChevronDown size={15} /></div>
        <div className="sidebar-section-label">ESPACE COMMUN</div>
        <nav className="side-nav">
          {nav.map(({ id, label, icon: Icon, badge }) => (
            <button className={`nav-item ${active === id ? 'nav-active' : ''}`} key={id} onClick={() => { onNavigate(id); closeMenu() }} type="button">
              <Icon size={17} strokeWidth={1.8} /><span>{label}</span>
              {badge ? <span className="nav-count">{badge}</span> : null}
            </button>
          ))}
        </nav>
        {sidebarExtra?.(closeMenu)}
        <div className="sidebar-bottom">
          <div className="sidebar-help"><CircleHelp size={16} /><span>Besoin d’aide ?</span><ArrowRight size={14} /></div>
          <button className="profile-button" onClick={() => { setAccountOpen(true); closeMenu() }} aria-label="Mon compte" type="button">
            <span className="profile-avatar">{initial(user.name)}</span>
            <span className="profile-copy"><strong>{user.name}</strong><small>{roleLabel(user.role)}</small></span>
            <Settings size={15} />
          </button>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <button className="mobile-menu icon-button" onClick={() => setMenuOpen(true)} aria-label="Ouvrir le menu" type="button"><Menu size={19} /></button>
          <div className="breadcrumbs"><span>Le lieu</span><ChevronRight size={14} /><strong>{nav.find((item) => item.id === active)?.label}</strong></div>
          <div className="topbar-right">
            <span className="today-label">{formatDate(today, { weekday: 'long', day: 'numeric', month: 'long' })}</span>
            <span className="topbar-avatar">{initial(user.name)}</span>
          </div>
        </header>
        <div className="content-area">
          {notice && <div className="notice-banner" role="status">{notice}<button onClick={onDismissNotice} aria-label="Fermer" type="button"><X size={15} /></button></div>}
          {children}
        </div>
        <footer className="app-footer"><span>Créneau <span>·</span> Le lieu en commun</span><span>Fait pour se retrouver.</span></footer>
      </main>

      {overlays}
      {accountOpen && <AccountDialog onClose={() => setAccountOpen(false)} onSignOut={() => void signOut()} />}
      {menuOpen && <button className="mobile-backdrop" aria-label="Fermer le menu" onClick={closeMenu} type="button" />}
    </div>
  )
}
