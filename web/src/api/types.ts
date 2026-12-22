// Shapes returned by the API (see app/api/chat.py and app/api/console.py).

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
