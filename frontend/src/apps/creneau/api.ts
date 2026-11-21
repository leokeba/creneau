import { ApiError, request } from '../../core/api'
import type {
  RecurrenceChange,
  Reservation,
  ReservationCreate,
  ReservationEdit,
  ReservationResult,
  Scope,
  Space,
  SpaceInput,
} from './types'

const BASE = '/api/creneau'

type Overlap = { allow_conflicts?: boolean }

export const creneauApi = {
  spaces: () => request<Space[]>(`${BASE}/spaces`),
  createSpace: (body: SpaceInput) => request<Space>(`${BASE}/spaces`, { method: 'POST', json: body }),
  updateSpace: (id: string, body: SpaceInput) => request<Space>(`${BASE}/spaces/${id}`, { method: 'PATCH', json: body }),
  deleteSpace: (id: string) => request<void>(`${BASE}/spaces/${id}`, { method: 'DELETE' }),

  reservations: (start: Date, end: Date) => {
    const query = new URLSearchParams({ start: start.toISOString(), end: end.toISOString() })
    return request<Reservation[]>(`${BASE}/reservations?${query}`)
  },
  pending: () => request<Reservation[]>(`${BASE}/reservations/pending`),
  mine: () => request<Reservation[]>(`${BASE}/reservations/mine`),

  create: (body: ReservationCreate) =>
    request<ReservationResult>(`${BASE}/reservations`, { method: 'POST', json: body }),
  edit: (id: string, body: ReservationEdit & Overlap) =>
    request<ReservationResult>(`${BASE}/reservations/${id}`, { method: 'PATCH', json: body }),
  changeRecurrence: (id: string, body: RecurrenceChange & Overlap) =>
    request<ReservationResult>(`${BASE}/reservations/${id}/recurrence`, { method: 'PUT', json: body }),
  approve: (id: string, body: { scope: Scope } & Overlap) =>
    request<ReservationResult>(`${BASE}/reservations/${id}/approve`, { method: 'POST', json: body }),
  reject: (id: string, body: { scope: Scope; reason: string }) =>
    request<ReservationResult>(`${BASE}/reservations/${id}/reject`, { method: 'POST', json: body }),
  cancel: (id: string, body: { scope: Scope }) =>
    request<ReservationResult>(`${BASE}/reservations/${id}/cancel`, { method: 'POST', json: body }),
}

/** The overlapping reservations carried by a 409, if that is what `error` is. */
export function overlapsOf(error: unknown): Reservation[] {
  if (!(error instanceof ApiError) || error.status !== 409) return []
  return Array.isArray(error.data.conflicts) ? (error.data.conflicts as Reservation[]) : []
}
