import type { ReactNode } from 'react'
import { CalendarDays, X } from 'lucide-react'

export function EmptyState({ title, text }: { title: string; text: string }) {
  return (
    <div className="empty-state">
      <div className="empty-icon"><CalendarDays size={22} /></div>
      <h3>{title}</h3>
      <p>{text}</p>
    </div>
  )
}

export function Loading({ label }: { label: string }) {
  return <div className="calendar-loading">{label}</div>
}

export function PageHeading({
  eyebrow,
  title,
  text,
  children,
  className = '',
}: {
  eyebrow: ReactNode
  title: ReactNode
  text: string
  children?: ReactNode
  className?: string
}) {
  return (
    <section className={`page-heading ${className}`}>
      <div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{text}</p></div>
      {children}
    </section>
  )
}

/** A dialog that closes on backdrop click and on its close button. */
export function Modal({
  labelledBy,
  className,
  onClose,
  children,
}: {
  labelledBy: string
  className: string
  onClose: () => void
  children: ReactNode
}) {
  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section aria-labelledby={labelledBy} aria-modal="true" className={`modal ${className}`} role="dialog">
        {children}
      </section>
    </div>
  )
}

export function CloseButton({ onClick }: { onClick: () => void }) {
  return <button className="icon-button" aria-label="Fermer" onClick={onClick} type="button"><X size={19} /></button>
}
