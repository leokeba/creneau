/**
 * HTTP client shared by every app. Errors from the server arrive as
 * `{ detail: string }` or `{ detail: { message, ...data } }` (see server/core/errors.py).
 */

export class ApiError extends Error {
  readonly status: number
  readonly data: Record<string, unknown>

  constructor(message: string, status: number, data: Record<string, unknown> = {}) {
    super(message)
    this.status = status
    this.data = data
  }
}

const FALLBACK_MESSAGE = 'Une erreur est survenue. Réessayez.'

type RequestOptions = Omit<RequestInit, 'body'> & { json?: unknown }

export async function request<T>(path: string, { json, headers, ...options }: RequestOptions = {}): Promise<T> {
  const response = await fetch(path, {
    ...options,
    credentials: 'include',
    headers: { ...(json !== undefined ? { 'Content-Type': 'application/json' } : {}), ...headers },
    body: json !== undefined ? JSON.stringify(json) : undefined,
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null
    const detail = body?.detail
    if (typeof detail === 'string') throw new ApiError(detail, response.status)
    if (detail && typeof detail === 'object') {
      const { message, ...data } = detail as { message?: string }
      throw new ApiError(message ?? FALLBACK_MESSAGE, response.status, data)
    }
    throw new ApiError(FALLBACK_MESSAGE, response.status)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : FALLBACK_MESSAGE
}
