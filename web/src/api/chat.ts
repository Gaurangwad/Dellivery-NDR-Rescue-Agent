import { call, post } from './http'
import type { ChatView } from './types'

export const chatApi = {
  get: (id: string) => call<ChatView>(`/api/chat/${id}`),
  send: (id: string, text: string) => call<{ messages: { text: string }[] }>(`/api/chat/${id}/messages`, post({ text })),
  events: (id: string) => `/api/chat/${id}/events`,
}
