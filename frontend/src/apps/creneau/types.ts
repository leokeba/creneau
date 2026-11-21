/** Mirrors server/apps/creneau/models.py. */

export type Space = {
  id: string
  name: string
  description: string
  color: string
}

export type SpaceInput = Omit<Space, 'id'>

export type Status = 'pending' | 'approved' | 'rejected' | 'cancelled'
export type Frequency = 'weekly' | 'biweekly' | 'custom'
/** Which occurrences of a recurring booking an action applies to. */
export type Scope = 'one' | 'following' | 'series'

export type Recurrence = {
  frequency: Frequency
  /** 0 = Monday … 6 = Sunday; only for the custom frequency. */
  weekdays?: number[]
  until_date: string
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
  status: Status
  user_id: string
  organizer: string
  rejection_reason: string
  is_exception: boolean
  recurrence_frequency: Frequency | null
  recurrence_weekdays: number[]
  recurrence_until: string | null
}

export type ReservationResult = {
  reservations: Reservation[]
  conflicts: Reservation[]
  email_warnings: string[]
}

export type ReservationCreate = {
  title: string
  description: string
  space_id: string
  starts_at: string
  ends_at: string
  recurrence: Recurrence | null
}

export type ReservationEdit = Partial<Pick<ReservationCreate, 'title' | 'description' | 'space_id' | 'starts_at' | 'ends_at'>> & {
  scope: Scope
}

export type RecurrenceChange = {
  scope: 'following' | 'series'
  starts_at: string
  ends_at: string
  space_id: string
  recurrence: Recurrence
}

export type Page = 'agenda' | 'mine' | 'requests' | 'admin'
export type CalendarView = 'day' | 'week' | 'month' | 'list'
