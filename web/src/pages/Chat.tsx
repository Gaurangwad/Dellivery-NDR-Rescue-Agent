import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { chatApi } from '../api/chat'
import { ApiError } from '../api/http'
import type { ChatMessage, ChatView } from '../api/types'
import { fmtTime } from '../lib/format'
import { useEvents } from '../lib/hooks'

const PLACEHOLDER: Record<string, string> = {
  en: 'Type a message',
  hi: 'संदेश लिखें',
  hinglish: 'Message likhein',
  ta: 'செய்தியை உள்ளிடவும்',
  tanglish: 'Message type pannunga',
}

export default function Chat() {
  const { id = '' } = useParams()
  const [view, setView] = useState<ChatView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [pending, setPending] = useState<ChatMessage | null>(null)
  const [typing, setTyping] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    try {
      setView(await chatApi.get(id))
      setError(null)
    } catch (e) {
      setError(e instanceof ApiError && e.status === 404 ? 'This chat link is not valid.' : 'Could not load the chat.')
    }
  }, [id])

  useEffect(() => { void load() }, [load])
  useEvents(id ? chatApi.events(id) : null, load)
  useLayoutEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }) }, [view, pending, typing])

  async function send(e: React.FormEvent) {
    e.preventDefault()
    const t = text.trim()
    if (!t || pending) return
    setText('')
    setPending({ id: 'pending', seq: 1e9, from: 'customer', text: t, ts: new Date().toISOString() })
    setTyping(true)
    try {
      await chatApi.send(id, t)
      await load()
    } catch {
      setText(t)
      setError('Message not sent. Please try again.')
    } finally {
      setPending(null)
      setTyping(false)
    }
  }

  if (error && !view) {
    return <div className="grid h-full place-items-center chat-wallpaper p-6 text-center text-slate-600">{error}</div>
  }

  const msgs = [...(view?.messages ?? []), ...(pending ? [pending] : [])]
  const lang = view?.language ?? 'en'
  return (
    <div className="mx-auto flex h-full max-w-xl flex-col bg-white shadow-xl sm:my-0">
      <header className="flex items-center gap-3 bg-wa-header px-4 py-3 text-white">
        <div className="grid size-10 shrink-0 place-items-center rounded-full bg-white/15 font-semibold">
          {(view?.brand ?? '…').slice(0, 1).toUpperCase()}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 font-semibold">
            {view?.brand ?? 'Loading…'} <span className="text-xs font-normal text-white/70">via Dellivery</span>
          </div>
          <div className="truncate text-xs text-white/80">
            {view ? `${view.item} · ₹${view.amount} · ${view.awb}` : ' '}
          </div>
        </div>
      </header>

      {view?.with_human && (
        <div className="bg-amber-50 px-4 py-2 text-center text-xs text-amber-900">
          You are chatting with a person from our delivery desk.
        </div>
      )}

      <main className="chat-wallpaper flex-1 overflow-y-auto px-3 py-4">
        <div className="mx-auto mb-4 w-fit rounded-lg bg-amber-50/90 px-3 py-1.5 text-center text-[11px] text-amber-900 shadow-sm">
          Messages about your delivery. Reply STOP to stop messages.
        </div>
        <ul className="flex flex-col gap-1.5">
          {msgs.map((m) => <Bubble key={m.id} m={m} pending={m.id === 'pending'} />)}
          {typing && (
            <li className="w-fit rounded-lg rounded-tl-none bg-white px-3 py-2 shadow-sm" aria-label="typing">
              <span className="inline-flex gap-1">
                {[0, 150, 300].map((d) => (
                  <span key={d} className="size-1.5 animate-bounce rounded-full bg-slate-400" style={{ animationDelay: `${d}ms` }} />
                ))}
              </span>
            </li>
          )}
        </ul>
        <div ref={bottom} />
      </main>

      {view?.opted_out ? (
        <footer className="bg-slate-100 px-4 py-3 text-center text-sm text-slate-500">
          You won't get more messages about this order.
        </footer>
      ) : (
        <form onSubmit={send} className="flex items-end gap-2 bg-slate-100 px-3 py-2">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void send(e) } }}
            rows={1}
            maxLength={2000}
            placeholder={PLACEHOLDER[lang] ?? PLACEHOLDER.en}
            className="max-h-32 min-h-10 flex-1 resize-none rounded-3xl border-0 bg-white px-4 py-2.5 text-[15px] outline-none ring-wa-accent focus:ring-2"
            aria-label="Message"
          />
          <button
            type="submit"
            disabled={!text.trim() || !!pending}
            className="grid size-10 shrink-0 place-items-center rounded-full bg-wa-accent text-white transition active:scale-95 disabled:opacity-40"
            aria-label="Send"
          >
            <svg viewBox="0 0 24 24" className="size-5 fill-current"><path d="M3.4 20.4 21 12 3.4 3.6 3.39 10.13 15 12 3.39 13.87z" /></svg>
          </button>
        </form>
      )}
      {error && view && <div className="bg-red-50 px-4 py-1.5 text-center text-xs text-red-700">{error}</div>}
    </div>
  )
}

function Bubble({ m, pending }: { m: ChatMessage; pending: boolean }) {
  const mine = m.from === 'customer'
  return (
    <li className={`flex ${mine ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`relative max-w-[85%] whitespace-pre-wrap break-words rounded-lg px-2.5 pt-1.5 pb-1 text-[15px] leading-snug text-ink shadow-sm ${
          mine ? 'rounded-tr-none bg-wa-out' : 'rounded-tl-none bg-white'
        }`}
      >
        {m.from === 'agent' && <div className="mb-0.5 text-xs font-semibold text-wa-accent">Delivery desk</div>}
        <Linkify text={m.text} />
        <span className="float-right ml-2 mt-1.5 flex items-center gap-0.5 text-[10px] text-slate-500">
          {pending ? '…' : fmtTime(m.ts)}
          {mine && !pending && <Ticks />}
        </span>
      </div>
    </li>
  )
}

function Ticks() {
  return (
    <svg viewBox="0 0 16 11" className="h-2.5 w-3.5 fill-sky-500" aria-label="delivered">
      <path d="M11.07.65 4.6 7.12 1.93 4.45.5 5.88l4.1 4.1 7.9-7.9zM15.5.65 9.03 7.12l-.71-.71-1.42 1.42 2.13 2.13 7.9-7.9z" />
    </svg>
  )
}

function Linkify({ text }: { text: string }) {
  const parts = text.split(/(https?:\/\/\S+)/g)
  return (
    <>
      {parts.map((p, i) =>
        /^https?:\/\//.test(p) ? (
          <a key={i} href={p} target="_blank" rel="noreferrer" className="break-all text-sky-700 underline">{p}</a>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </>
  )
}
