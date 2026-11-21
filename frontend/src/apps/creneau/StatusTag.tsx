import type { Status } from './types'
import './creneau.css'

const LABELS: Record<Status, string> = {
  pending: 'En attente',
  approved: 'Confirmée',
  rejected: 'Refusée',
  cancelled: 'Annulée',
}

export function StatusTag({ status }: { status: Status }) {
  return <span className={`status-tag status-${status}`}><span />{LABELS[status]}</span>
}
