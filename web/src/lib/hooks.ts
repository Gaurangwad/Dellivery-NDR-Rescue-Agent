import { useEffect, useRef } from 'react'

export type BusEvent = { type: string; id?: string }

/**
 * Subscribe to a server-sent event stream. Events arriving close together are batched into one
 * onEvents call, so a burst of writes causes one reload, not ten. Reconnects after a drop.
 */
export function useEvents(url: string | null, onEvents: (events: BusEvent[]) => void, batchMs = 250) {
  const cb = useRef(onEvents)
  cb.current = onEvents
  useEffect(() => {
    if (!url) return
    let es: EventSource | null = null
    let retry: ReturnType<typeof setTimeout> | undefined
    let flush: ReturnType<typeof setTimeout> | undefined
    let pending: BusEvent[] = []
    let closed = false
    const push = (e: BusEvent) => {
      pending.push(e)
      flush ??= setTimeout(() => { flush = undefined; const batch = pending; pending = []; cb.current(batch) }, batchMs)
    }
    const open = () => {
      es = new EventSource(url)
      es.onmessage = (m) => { try { push(JSON.parse(m.data) as BusEvent) } catch { push({ type: 'unknown' }) } }
      es.addEventListener('ready', () => push({ type: 'ready' }))  // (re)connected: catch up
      es.onerror = () => { es?.close(); if (!closed) retry = setTimeout(open, 3000) }
    }
    open()
    return () => { closed = true; es?.close(); clearTimeout(retry); clearTimeout(flush) }
  }, [url, batchMs])
}

/** True if a batch concerns this conversation (or is a reconnect, after which anything may have changed). */
export const touches = (events: BusEvent[], id: string) =>
  events.some((e) => e.id === id || e.type === 'ready' || e.type === 'unknown')
