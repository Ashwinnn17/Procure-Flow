export class ApiError extends Error {
  constructor(message: string, public status = 0, public ambiguous = false) { super(message) }
}
let csrf = ''
export function setCsrf(value: string) { csrf = value }
export async function api<T>(path: string, method = 'GET', body?: unknown, idempotencyKey?: string): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 120000)
  try {
    const response = await fetch('/api' + path, { method, credentials: 'same-origin', signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(method !== 'GET' ? { 'X-CSRF-Token': csrf } : {}), ...(idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
    const data = await response.json().catch(() => null)
    if (!response.ok) {
      const detail = data?.detail
      const message = Array.isArray(detail) ? detail.map((d: { loc: string[]; msg: string }) => `${d.loc.join('.')}: ${d.msg}`).join('; ') : typeof detail === 'string' ? detail : `Service returned ${response.status}.`
      throw new ApiError(message, response.status, method !== 'GET' && response.status >= 500)
    }
    if (data === null) throw new ApiError('The service returned an unreadable response.', 0, method !== 'GET')
    return data as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError('Connection lost or request timed out. The operation may still be running.', 0, method !== 'GET')
  } finally { clearTimeout(timer) }
}
