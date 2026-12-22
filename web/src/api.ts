import { useEffect, useRef } from 'react'

// Thin fetch helpers. The console token and agent name live in localStorage (set on the
// console's sign-in strip); the customer chat needs neither.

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

async function call<T>(path: string, init: RequestInit = {}, console = false): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  if (console) {
    if (store.token) headers.set('Authorization', `Bearer ${store.token}`)
    if (store.agent) headers.set('X-Agent', store.agent)
  }
  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new ApiError(res.status, typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return res.json() as Promise<T>
}

export const chatApi = {
  get: (id: string) => call<ChatView>(`/api/chat/${id}`),
  send: (id: string, text: string) =>
    call<{ messages: { text: string }[] }>(`/api/chat/${id}/messages`, { method: 'POST', body: JSON.stringify({ text }) }),
  events: (id: string) => `/api/chat/${id}/events`,
}

const c = <T,>(path: string, init?: RequestInit) => call<T>(`/api/console${path}`, init, true)

export const consoleApi = {
  list: (params: Record<string, string>) =>
    c<ConvList>(`/conversations?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== ''))}`),
  get: (id: string) => c<ConvDetail>(`/conversations/${id}`),
  takeover: (id: string) => c<{ ok: boolean }>(`/conversations/${id}/takeover`, { method: 'POST' }),
  handback: (id: string) => c<{ ok: boolean }>(`/conversations/${id}/handback`, { method: 'POST' }),
  say: (id: string, text: string) =>
    c<{ ok: boolean }>(`/conversations/${id}/messages`, { method: 'POST', body: JSON.stringify({ text }) }),
  reveal: (id: string) => c<Revealed>(`/conversations/${id}/reveal`, { method: 'POST' }),
  metrics: (params: Record<string, string>) =>
    c<Metrics>(`/metrics?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== ''))}`),
  brands: () => c<{ brands: Record<string, unknown>[] }>(`/brands`),
  sandbox: (body: { reason_code: string; language: string; customer_name: string }) =>
    c<{ conversation_id: string; chat_url: string; awb: string }>(`/sandbox/ndr`, { method: 'POST', body: JSON.stringify(body) }),
  events: () => `/api/console/events${store.token ? `?token=${encodeURIComponent(store.token)}` : ''}`,
}

// ---------------------------------------------------------------- types

export interface ChatMessage { id: string; seq: number; from: 'customer' | 'bot' | 'agent' | 'system'; text: string; ts: string }
export interface ChatView {
  id: string; brand: string; item: string; amount: number; awb: string; language: string
  state: string; with_human: boolean; opted_out: boolean; messages: ChatMessage[]
}

export interface ConvRow {
  id: string; awb: string; brand: string; reason_code: string; flow: string; state: string
  outcome: string | null; language: string; needs_human: boolean; needs_human_reason: string | null
  human_owner: string | null; customer: string; city: string; cod_amount: number; source: string
  reminded: boolean; created_at: string; updated_at: string; last_message: string | null; last_from: string | null
}
export interface ConvList { items: ConvRow[]; more: boolean; facets: { brands: string[]; reasons: string[]; languages: string[] } }

export interface TimelineItem { kind: 'event' | 'write' | 'tms' | 'llm'; ts: string; type: string; detail: Record<string, unknown> }
export interface ConvDetail {
  conversation: ConvRow & { context_expect: string | null; state_before_human: string | null }
  shipment: Record<string, string | number | null>
  messages: { seq: number; from: string; text: string; source: string | null; status: string; ts: string }[]
  timeline: TimelineItem[]
}
export interface Revealed { name: string; phone: string; address: Record<string, string | null> }

type Dist = { median: number | null; p90: number | null; n: number }
type Breakdown = { key: string; conversations: number; rescued: number; rto: number; rescue_rate: number | null }[]
export interface Metrics {
  window: { brand: string | null; days: number | null; conversations: number }
  funnel: Record<string, number | null>
  outcomes: Record<string, number>
  rates: Record<string, number | null>
  queue: { needs_human: number; with_human: number; reasons: Record<string, number> }
  timing_s: { first_contact: Dist; resolve: Dist }
  cost: { llm_inr: number; channel_inr: number; llm_calls: number; llm_failed: number; per_rescued_inr: number | null; saved_inr_estimate: number; assumptions: string }
  safety: { messages_after_opt_out: number; promise_requests_refused: number; llm_replies_rejected_by_guard: number; writes: Record<string, number> }
  by_brand: Breakdown; by_language: Breakdown; by_flow: Breakdown
}

// ---------------------------------------------------------------- live updates


/** Subscribe to a server-sent event stream; calls onEvent for each message, reconnects on drop. */
export function useEvents(url: string | null, onEvent: () => void) {
  const cb = useRef(onEvent)
  cb.current = onEvent
  useEffect(() => {
    if (!url) return
    let es: EventSource | null = null
    let retry: ReturnType<typeof setTimeout> | undefined
    let closed = false
    const open = () => {
      es = new EventSource(url)
      es.onmessage = () => cb.current()
      es.addEventListener('ready', () => cb.current())
      es.onerror = () => {
        es?.close()
        if (!closed) retry = setTimeout(open, 3000)
      }
    }
    open()
    return () => { closed = true; es?.close(); clearTimeout(retry) }
  }, [url])
}

export const fmtTime = (iso: string) =>
  new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })
export const fmtDateTime = (iso: string) =>
  new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })
