export type User = {
  id: string
  name: string
  email: string
  role: 'admin' | 'member'
  active: boolean
}

export type Member = User & {
  created_at: string
}

export type Invitation = {
  id: string
  created_at: string
  expires_at: string
  redeemed_at: string | null
  revoked_at: string | null
}

export type Space = {
  id: string
  name: string
  description: string
  color: string
}

export type Reservation = {
  id: string
  series_id: string | null
  occurrence_index: number
  title: string
  description: string
  space_id: string
  space_name: string
  space_color: string
  starts_at: string
  ends_at: string
  original_start: string
  status: 'pending' | 'approved' | 'rejected' | 'cancelled'
  user_id: string
  organizer: string
  rejection_reason: string
  is_exception: boolean
  recurrence_frequency: Exclude<RecurrenceFrequency, 'none'> | null
  recurrence_weekdays: number[]
  recurrence_until: string | null
}

export type ReservationResult = {
  reservations: Reservation[]
  conflicts: Reservation[]
  email_warnings: string[]
}

export type Page = 'agenda' | 'requests' | 'mine' | 'admin'
export type CalendarView = 'day' | 'week' | 'month' | 'list'
export type RecurrenceFrequency = 'none' | 'weekly' | 'biweekly' | 'custom'
