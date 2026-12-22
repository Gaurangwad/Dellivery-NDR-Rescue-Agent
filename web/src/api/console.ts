import { call, post, qs, store } from './http'
import type { ConvDetail, ConvList, Metrics, Revealed } from './types'

const desk = <T,>(path: string, init?: RequestInit) => call<T>(`/api/console${path}`, init, true)
type Ok = { ok: boolean }

export const consoleApi = {
  list: (params: Record<string, string>) => desk<ConvList>(`/conversations?${qs(params)}`),
  get: (id: string) => desk<ConvDetail>(`/conversations/${id}`),
  takeover: (id: string) => desk<Ok>(`/conversations/${id}/takeover`, post()),
  handback: (id: string) => desk<Ok>(`/conversations/${id}/handback`, post()),
  say: (id: string, text: string) => desk<Ok>(`/conversations/${id}/messages`, post({ text })),
  reveal: (id: string) => desk<Revealed>(`/conversations/${id}/reveal`, post()),
  metrics: (params: Record<string, string>) => desk<Metrics>(`/metrics?${qs(params)}`),
  brands: () => desk<{ brands: Record<string, unknown>[] }>('/brands'),
  sandbox: (body: { reason_code: string; language: string; customer_name: string }) =>
    desk<{ conversation_id: string; chat_url: string; awb: string }>('/sandbox/ndr', post(body)),
  events: () => `/api/console/events${store.token ? `?token=${encodeURIComponent(store.token)}` : ''}`,
}
