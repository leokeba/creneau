/** Shared accounts: the same users, session and invitations for every app. */
import { request } from './api'

export type Role = 'admin' | 'member'

export type User = {
  id: string
  name: string
  email: string
  role: Role
  active: boolean
}

export type Member = User & { created_at: string }

export type Invitation = {
  id: string
  created_at: string
  expires_at: string
  redeemed_at: string | null
  revoked_at: string | null
}

export type CreatedInvitation = { id: string; expires_at: string; token: string }

export type CreatedPasswordReset = { expires_at: string; token: string }

export type RegisterInput = { name: string; email: string; password: string; invite_token?: string }

export const accountsApi = {
  session: () => request<{ user: User | null; has_users: boolean }>('/api/session'),
  register: (body: RegisterInput) => request<{ user: User }>('/api/auth/register', { method: 'POST', json: body }),
  login: (body: { email: string; password: string }) =>
    request<{ user: User }>('/api/auth/login', { method: 'POST', json: body }),
  logout: () => request<void>('/api/auth/logout', { method: 'POST' }),
  requestPasswordReset: (email: string) =>
    request<void>('/api/auth/password-reset', { method: 'POST', json: { email } }),
  confirmPasswordReset: (token: string, password: string) =>
    request<{ user: User }>('/api/auth/password-reset/confirm', { method: 'POST', json: { token, password } }),

  updateProfile: (name: string) => request<User>('/api/account', { method: 'PATCH', json: { name } }),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>('/api/account/password', {
      method: 'POST',
      json: { current_password: currentPassword, new_password: newPassword },
    }),

  members: () => request<Member[]>('/api/members'),
  updateMember: (id: string, changes: { active?: boolean; role?: Role }) =>
    request<Member>(`/api/members/${id}`, { method: 'PATCH', json: changes }),
  createPasswordReset: (id: string) =>
    request<CreatedPasswordReset>(`/api/members/${id}/password-reset`, { method: 'POST' }),

  invitations: () => request<Invitation[]>('/api/invitations'),
  createInvitation: () => request<CreatedInvitation>('/api/invitations', { method: 'POST' }),
  revokeInvitation: (id: string) => request<void>(`/api/invitations/${id}`, { method: 'DELETE' }),
  emailInvitation: (id: string, email: string, token: string) =>
    request<{ sent: boolean }>(`/api/invitations/${id}/email`, { method: 'POST', json: { email, token } }),
}

/** A link to this app carrying a one-use token: an invitation or a password reset. */
export function tokenLink(parameter: 'invite' | 'reset', token: string) {
  const url = new URL(window.location.href)
  url.search = ''
  url.hash = ''
  url.searchParams.set(parameter, token)
  return url.toString()
}

export const initial = (name: string) => name.trim().slice(0, 1).toUpperCase()
export const roleLabel = (role: Role) => (role === 'admin' ? 'Administrateur' : 'Membre')
