// Fetch wrapper shared by the chat and console APIs.

export const store = {
  get token() { return localStorage.getItem('console_token') ?? '' },
  set token(v: string) { localStorage.setItem('console_token', v) },
  get agent() { return localStorage.getItem('agent_name') ?? '' },
  set agent(v: string) { localStorage.setItem('agent_name', v) },
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function call<T>(path: string, init: RequestInit = {}, asDesk = false): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  if (asDesk) {
    if (store.token) headers.set('Authorization', `Bearer ${store.token}`)
    if (store.agent) headers.set('X-Agent', store.agent)
  }
  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let detail: unknown = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new ApiError(res.status, typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return res.json() as Promise<T>
}

export const post = (body?: unknown): RequestInit =>
  ({ method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

/** Query string from a filter object, leaving out empty values. */
export const qs = (params: Record<string, string>) =>
  new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '')).toString()
