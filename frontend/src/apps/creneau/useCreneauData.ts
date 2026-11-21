import { useCallback, useEffect, useState } from 'react'
import { messageFrom } from '../../core/api'
import { creneauApi } from './api'
import type { Page, Reservation, Space } from './types'

type Data = {
  spaces: Space[]
  /** Active reservations in the visible agenda range. */
  agenda: Reservation[]
  /** Pending requests (admins only; also drives the navigation badge). */
  pending: Reservation[]
  /** Active reservations over the span of the pending requests. */
  aroundPending: Reservation[]
  mine: Reservation[]
}

const EMPTY: Data = { spaces: [], agenda: [], pending: [], aroundPending: [], mine: [] }

async function activeAround(requests: Reservation[]) {
  if (requests.length === 0) return []
  const starts = requests.map((item) => new Date(item.starts_at).getTime())
  const ends = requests.map((item) => new Date(item.ends_at).getTime())
  return creneauApi.reservations(new Date(Math.min(...starts)), new Date(Math.max(...ends)))
}

async function load(isAdmin: boolean, page: Page, start: Date, end: Date): Promise<Data> {
  const [spaces, agenda, pending, mine] = await Promise.all([
    creneauApi.spaces(),
    creneauApi.reservations(start, end),
    isAdmin ? creneauApi.pending() : Promise.resolve([]),
    page === 'mine' ? creneauApi.mine() : Promise.resolve([]),
  ])
  const aroundPending = page === 'requests' ? await activeAround(pending) : []
  return { spaces, agenda, pending, aroundPending, mine }
}

/** Everything Créneau shows, reloaded when the page or range changes, or on `refresh()`. */
export function useCreneauData({ isAdmin, page, start, end }: { isAdmin: boolean; page: Page; start: Date; end: Date }) {
  const [data, setData] = useState<Data>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  const startTime = start.getTime()
  const endTime = end.getTime()

  useEffect(() => {
    // Ignore responses that arrive after a newer request started.
    let current = true
    load(isAdmin, page, new Date(startTime), new Date(endTime))
      .then((next) => { if (current) { setData(next); setError('') } })
      .catch((loadError: unknown) => { if (current) setError(messageFrom(loadError)) })
      .finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [isAdmin, page, startTime, endTime, version])

  const refresh = useCallback(() => setVersion((value) => value + 1), [])
  return { ...data, loading, error, refresh }
}
