import { useEffect, useState } from 'react'

/** The current date, refreshed every minute so "today" rolls over at midnight. */
export function useToday() {
  const [today, setToday] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setInterval(() => setToday(new Date()), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  return today
}
