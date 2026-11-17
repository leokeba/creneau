import type { Invitation, Member, Reservation, ReservationResult, Space, User } from './types'

export class ApiError extends Error {
  status: number
  conflicts: unknown[]

  constructor(message: string, status: number, conflicts: unknown[] = []) {
    super(message)
    this.status = status
    this.conflicts = conflicts
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...options,
    credentials: 'include',
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      detail?: string | { message?: string; conflicts?: unknown[] }
    } | null
    const detail = body?.detail
    const message = typeof detail === 'string'
      ? detail
      : detail?.message ?? 'Une erreur est survenue. Réessayez.'
    const conflicts = typeof detail === 'object' && detail !== null
      ? detail.conflicts ?? []
      : []
    throw new ApiError(message, response.status, conflicts)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  session: () => request<{ user: User | null; has_users: boolean }>('/api/session'),
  register: (body: { name: string; email: string; password: string; invite_token?: string }) =>
    request<{ user: User }>('/api/auth/register', { method: 'POST', body: JSON.stringify(body) }),
  login: (body: { email: string; password: string }) =>
    request<{ user: User }>('/api/auth/login', { method: 'POST', body: JSON.stringify(body) }),
  logout: () => request<void>('/api/auth/logout', { method: 'POST' }),
  members: () => request<Member[]>('/api/members'),
  updateMember: (id: string, active: boolean) =>
    request<Member>(`/api/members/${id}`, { method: 'PATCH', body: JSON.stringify({ active }) }),
  invitations: () => request<Invitation[]>('/api/invitations'),
  createInvitation: () =>
    request<{ id: string; expires_at: string; token: string }>('/api/invitations', { method: 'POST' }),
  revokeInvitation: (id: string) => request<void>(`/api/invitations/${id}`, { method: 'DELETE' }),
  emailInvitation: (id: string, email: string, token: string) =>
    request<{ sent: boolean }>(`/api/invitations/${id}/email`, {
      method: 'POST',
      body: JSON.stringify({ email, token }),
    }),
  spaces: () => request<Space[]>('/api/spaces'),
  reservations: (from: Date, to: Date) => {
    const query = new URLSearchParams({
      from_date: from.toISOString(),
      to_date: to.toISOString(),
    })
    return request<Reservation[]>(`/api/reservations?${query}`)
  },
  requests: () => request<Reservation[]>('/api/requests'),
  myReservations: () => request<Reservation[]>('/api/my-reservations'),
  createReservation: (body: object) =>
    request<ReservationResult>('/api/reservations', { method: 'POST', body: JSON.stringify(body) }),
  updateReservation: (id: string, body: object) =>
    request<ReservationResult>(`/api/reservations/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  createSpace: (body: object) =>
    request<Space>('/api/spaces', { method: 'POST', body: JSON.stringify(body) }),
  updateSpace: (id: string, body: object) =>
    request<Space>(`/api/spaces/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteSpace: (id: string) =>
    request<void>(`/api/spaces/${id}`, { method: 'DELETE' }),
}
