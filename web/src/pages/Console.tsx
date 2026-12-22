import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  ApiError, consoleApi, fmtDateTime, fmtTime, store, useEvents,
  type ConvDetail, type ConvList, type Metrics, type Revealed, type TimelineItem,
} from '../api'
import { Button, Card, Pill, Select, Stat, StateBadge, dur, pct } from '../components/ui'

const STATES = ['OPENED', 'COLLECTING', 'CONFIRMING', 'EXECUTING', 'HUMAN', 'RESOLVED', 'RTO_CONFIRMED', 'OPTED_OUT', 'CLOSED_NO_REPLY', 'CLOSED_ABUSE']
const OUTCOMES = ['reattempt', 'address_updated', 'prepaid', 'rto', 'opted_out', 'no_reply']

export default function Console() {
  const [authError, setAuthError] = useState(false)
  return (
    <div className="flex h-full flex-col">
      <TopBar />
      {authError && <TokenPrompt onSaved={() => setAuthError(false)} />}
      <div className="min-h-0 flex-1">
        <Routes>
          <Route path="metrics" element={<MetricsPage onAuth={() => setAuthError(true)} />} />
          <Route path="brands" element={<BrandsPage onAuth={() => setAuthError(true)} />} />
          <Route path="c/:id" element={<Inbox onAuth={() => setAuthError(true)} />} />
          <Route path="*" element={<Inbox onAuth={() => setAuthError(true)} />} />
        </Routes>
      </div>
    </div>
  )
}

function TopBar() {
  const [agent, setAgent] = useState(store.agent)
  const tab = ({ isActive }: { isActive: boolean }) =>
    `rounded-md px-3 py-1.5 text-sm font-medium ${isActive ? 'bg-white/15 text-white' : 'text-white/70 hover:text-white'}`
  return (
    <header className="flex flex-wrap items-center gap-3 bg-slate-900 px-4 py-2.5 text-white">
      <Link to="/console" className="mr-2 flex items-center gap-2 font-semibold">
        <span className="grid size-7 place-items-center rounded-lg bg-wa-accent text-xs">NDR</span>
        Rescue desk
      </Link>
      <nav className="flex gap-1">
        <NavLink to="/console" end className={tab}>Conversations</NavLink>
        <NavLink to="/console/metrics" className={tab}>Metrics</NavLink>
        <NavLink to="/console/brands" className={tab}>Brand rules</NavLink>
      </nav>
      <div className="ml-auto flex items-center gap-2 text-sm">
        <label className="text-white/60" htmlFor="agent">You are</label>
        <input id="agent" value={agent} placeholder="your name"
          onChange={(e) => { setAgent(e.target.value); store.agent = e.target.value }}
          className="w-32 rounded-md bg-white/10 px-2 py-1 text-white placeholder:text-white/40 outline-none focus:ring-2 focus:ring-white/40" />
      </div>
    </header>
  )
}

function TokenPrompt({ onSaved }: { onSaved: () => void }) {
  const [t, setT] = useState('')
  return (
    <form className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm"
      onSubmit={(e) => { e.preventDefault(); store.token = t; onSaved(); location.reload() }}>
      <span className="text-amber-900">This console needs its access token.</span>
      <input type="password" value={t} onChange={(e) => setT(e.target.value)} placeholder="console token" autoComplete="off"
        className="rounded-md bg-white px-2 py-1 ring-1 ring-amber-300 outline-none" />
      <Button type="submit" kind="primary">Save</Button>
    </form>
  )
}

function useAuthCatch(onAuth: () => void) {
  return useCallback((e: unknown) => {
    if (e instanceof ApiError && e.status === 401) onAuth()
    else console.error(e)
  }, [onAuth])
}

// ------------------------------------------------------------------ inbox

function Inbox({ onAuth }: { onAuth: () => void }) {
  const { id } = useParams()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<ConvList | null>(null)
  const [page, setPage] = useState(0)
  const handle = useAuthCatch(onAuth)
  const filters = useMemo(() => ({
    state: params.get('state') ?? '', brand: params.get('brand') ?? '', reason: params.get('reason') ?? '',
    language: params.get('language') ?? '', outcome: params.get('outcome') ?? '',
    needs_human: params.get('needs_human') ?? '', q: params.get('q') ?? '',
  }), [params])
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v); else p.delete(k)
    setParams(p, { replace: true })
    setPage(0)
  }
  const load = useCallback(() => {
    consoleApi.list({ ...filters, limit: '50', offset: String(page * 50) }).then(setData).catch(handle)
  }, [filters, page, handle])
  useEffect(load, [load])
  useEvents(consoleApi.events(), load)

  return (
    <div className="grid h-full min-h-0 grid-cols-1 lg:grid-cols-[minmax(380px,460px)_1fr]">
      <aside className={`flex min-h-0 flex-col border-r border-slate-200 bg-white ${id ? 'hidden lg:flex' : 'flex'}`}>
        <div className="space-y-2 border-b border-slate-200 p-3">
          <div className="flex gap-2">
            <input value={filters.q} onChange={(e) => set('q', e.target.value)} placeholder="Search AWB"
              className="min-w-0 flex-1 rounded-md bg-white px-2.5 py-1.5 text-sm ring-1 ring-slate-300 outline-none focus:ring-2 focus:ring-slate-500" />
            <SandboxButton onError={handle} />
          </div>
          <div className="flex flex-wrap gap-1.5">
            <Button kind={filters.needs_human === 'true' ? 'primary' : 'secondary'}
              onClick={() => set('needs_human', filters.needs_human === 'true' ? '' : 'true')}>Needs a person</Button>
            <Select label="State" value={filters.state} onChange={(v) => set('state', v)} options={STATES.map((s) => [s, s.replaceAll('_', ' ').toLowerCase()])} />
            <Select label="Outcome" value={filters.outcome} onChange={(v) => set('outcome', v)} options={OUTCOMES} />
            <Select label="Brand" value={filters.brand} onChange={(v) => set('brand', v)} options={data?.facets.brands ?? []} />
            <Select label="Reason" value={filters.reason} onChange={(v) => set('reason', v)} options={(data?.facets.reasons ?? []).map((r) => [r, r.replaceAll('_', ' ').toLowerCase()])} />
            <Select label="Language" value={filters.language} onChange={(v) => set('language', v)} options={data?.facets.languages ?? []} />
          </div>
        </div>
        <ul className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto">
          {data?.items.length === 0 && <li className="p-6 text-center text-sm text-slate-500">No conversations match.</li>}
          {data?.items.map((c) => (
            <li key={c.id}>
              <Link to={`/console/c/${c.id}?${params}`}
                className={`block px-3 py-2.5 hover:bg-slate-50 ${c.id === id ? 'bg-sky-50 hover:bg-sky-50' : ''}`}>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-slate-500">{c.awb}</span>
                  <span className="text-xs text-slate-500">· {c.brand}</span>
                  {c.needs_human && <Pill tone="red">{c.needs_human_reason ?? 'needs person'}</Pill>}
                  <span className="ml-auto text-[11px] text-slate-400">{fmtDateTime(c.updated_at)}</span>
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <StateBadge state={c.state} />
                  <span className="text-xs text-slate-500">{c.reason_code.replaceAll('_', ' ').toLowerCase()} · {c.language} · ₹{c.cod_amount}</span>
                  {c.outcome && c.outcome !== 'opted_out' && <Pill tone={['reattempt', 'address_updated', 'prepaid'].includes(c.outcome) ? 'green' : 'slate'}>{c.outcome}</Pill>}
                </div>
                {c.last_message && (
                  <p className="mt-1 truncate text-sm text-slate-600">
                    <span className="text-slate-400">{c.last_from === 'customer' ? `${c.customer}: ` : c.last_from === 'agent' ? 'Desk: ' : 'Bot: '}</span>
                    {c.last_message}
                  </p>
                )}
              </Link>
            </li>
          ))}
        </ul>
        <div className="flex items-center justify-between border-t border-slate-200 px-3 py-2 text-sm text-slate-500">
          <Button disabled={page === 0} onClick={() => setPage(page - 1)}>Newer</Button>
          <span>page {page + 1}</span>
          <Button disabled={!data?.more} onClick={() => setPage(page + 1)}>Older</Button>
        </div>
      </aside>
      <section className={`min-h-0 overflow-y-auto bg-slate-50 ${id ? 'block' : 'hidden lg:block'}`}>
        {id ? <Detail id={id} onAuth={onAuth} /> : (
          <div className="grid h-full place-items-center p-8 text-center text-sm text-slate-500">
            Pick a conversation to see its transcript, the TMS writes and its timeline.
          </div>
        )}
      </section>
    </div>
  )
}

function SandboxButton({ onError }: { onError: (e: unknown) => void }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [reason, setReason] = useState('CUSTOMER_NOT_REACHABLE')
  const [language, setLanguage] = useState('en')
  const [err, setErr] = useState('')
  const nav = useNavigate()
  async function create() {
    setBusy(true); setErr('')
    try {
      const r = await consoleApi.sandbox({ reason_code: reason, language, customer_name: 'Test Customer' })
      setOpen(false)
      window.open(r.chat_url, '_blank', 'noopener')
      nav(`/console/c/${r.conversation_id}`)
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'failed'); onError(e)
    } finally { setBusy(false) }
  }
  return (
    <div className="relative">
      <Button kind="primary" onClick={() => setOpen(!open)} title="Create a test NDR in the TMS sandbox">+ Test NDR</Button>
      {open && (
        <div className="absolute right-0 z-10 mt-1 w-72 space-y-2 rounded-lg bg-white p-3 shadow-lg ring-1 ring-slate-200">
          <p className="text-xs text-slate-500">Creates an NDR in the TMS sandbox, opens its chat in a new tab, and messages it like a real one.</p>
          <Select label="Reason" value={reason} onChange={setReason}
            options={['CUSTOMER_NOT_REACHABLE', 'ADDRESS_ISSUE', 'COD_NOT_READY', 'CUSTOMER_REFUSED', 'FUTURE_DELIVERY_REQUESTED']} />
          <Select label="Language" value={language} onChange={setLanguage} options={[['en', 'English'], ['hi', 'Hindi'], ['ta', 'Tamil']]} />
          {err && <p className="text-xs text-red-600">{err}</p>}
          <div className="flex justify-end gap-2">
            <Button onClick={() => setOpen(false)}>Cancel</Button>
            <Button kind="primary" disabled={busy} onClick={create}>{busy ? 'Creating…' : 'Create'}</Button>
          </div>
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ detail

function Detail({ id, onAuth }: { id: string; onAuth: () => void }) {
  const [d, setD] = useState<ConvDetail | null>(null)
  const [revealed, setRevealed] = useState<Revealed | null>(null)
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  const [tab, setTab] = useState<'timeline' | 'writes'>('timeline')
  const handle = useAuthCatch(onAuth)
  const load = useCallback(() => { consoleApi.get(id).then(setD).catch(handle) }, [id, handle])
  useEffect(() => { setD(null); setRevealed(null); setErr(''); load() }, [load])
  useEvents(consoleApi.events(), load)

  const act = async (p: Promise<unknown>) => {
    setErr('')
    try { await p; load() } catch (e) { setErr(e instanceof Error ? e.message : 'failed'); handle(e) }
  }
  if (!d) return <div className="p-6 text-sm text-slate-500">Loading…</div>
  const c = d.conversation
  const me = store.agent || 'desk'
  const mine = c.state === 'HUMAN' && c.human_owner === me
  const closed = ['OPTED_OUT', 'CLOSED_ABUSE'].includes(c.state)
  const timeline = tab === 'writes' ? d.timeline.filter((t) => t.kind === 'write' || t.kind === 'tms') : d.timeline

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link to="/console" className="text-sm text-slate-500 lg:hidden">← back</Link>
        <h2 className="font-mono text-lg font-semibold">{c.awb}</h2>
        <StateBadge state={c.state} />
        {c.outcome && <Pill tone="green">{c.outcome}</Pill>}
        {c.needs_human && <Pill tone="red">needs a person: {c.needs_human_reason}</Pill>}
        {c.human_owner && <Pill tone="amber">with {c.human_owner}</Pill>}
        <div className="ml-auto flex gap-2">
          <a href={`/chat/${c.id}`} target="_blank" rel="noreferrer"><Button>Customer view ↗</Button></a>
          {c.state !== 'HUMAN' ? (
            <Button kind="primary" disabled={closed} onClick={() => act(consoleApi.takeover(c.id))}
              title={closed ? 'Closed: the customer opted out or was abusive' : 'Pause the bot and reply yourself'}>Take over</Button>
          ) : (
            <Button onClick={() => act(consoleApi.handback(c.id))} disabled={!mine}>Hand back to bot</Button>
          )}
        </div>
      </div>
      {err && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{err}</div>}

      <div className="grid gap-4 xl:grid-cols-[1fr_380px]">
        <Card title="Transcript" right={<span className="text-xs text-slate-400">masked · {d.messages.length} messages</span>}>
          <ul className="max-h-[52vh] space-y-2 overflow-y-auto pr-1">
            {d.messages.map((m) => (
              <li key={m.seq} className={`flex ${m.from === 'customer' ? 'justify-start' : 'justify-end'}`}>
                <div className={`max-w-[80%] rounded-lg px-3 py-1.5 text-sm ${
                  m.from === 'customer' ? 'bg-white ring-1 ring-slate-200' : m.from === 'agent' ? 'bg-amber-50 ring-1 ring-amber-200' : 'bg-emerald-50 ring-1 ring-emerald-100'}`}>
                  <div className="mb-0.5 flex gap-2 text-[11px] text-slate-400">
                    <span className="font-medium text-slate-500">{m.from === 'customer' ? c.customer : m.from === 'agent' ? 'Desk' : 'Bot'}</span>
                    {m.source && m.from === 'bot' && <span>{m.source}</span>}
                    <span>{fmtTime(m.ts)}</span>
                  </div>
                  <div className="whitespace-pre-wrap break-words">{m.text}</div>
                </div>
              </li>
            ))}
          </ul>
          {c.state === 'HUMAN' && (
            <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { void act(consoleApi.say(c.id, text.trim())); setText('') } }}>
              <input value={text} onChange={(e) => setText(e.target.value)} disabled={!mine}
                placeholder={mine ? 'Reply as the desk… (no refunds, discounts or free delivery)' : `${c.human_owner} has this conversation`}
                className="min-w-0 flex-1 rounded-md px-3 py-2 text-sm ring-1 ring-slate-300 outline-none focus:ring-2 focus:ring-slate-500 disabled:bg-slate-100" />
              <Button kind="primary" type="submit" disabled={!mine || !text.trim()}>Send</Button>
            </form>
          )}
        </Card>

        <div className="space-y-4">
          <Card title="Shipment">
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              {([
                ['Brand', d.shipment.brand], ['Item', d.shipment.item], ['COD', `₹${d.shipment.cod_amount}`],
                ['Reason', String(d.shipment.reason_code).replaceAll('_', ' ').toLowerCase()],
                ['Courier said', d.shipment.courier_remark], ['Attempt', d.shipment.attempt_no],
                ['City', `${d.shipment.city} ${d.shipment.pincode}`], ['Customer', d.shipment.customer],
                ['Phone', d.shipment.phone], ['Language', c.language], ['Flow', c.flow], ['Came via', c.source],
              ] as [string, unknown][]).map(([k, v]) => (
                <div key={k} className="contents"><dt className="text-slate-500">{k}</dt><dd className="break-words text-slate-800">{String(v ?? '–')}</dd></div>
              ))}
            </dl>
            <div className="mt-3 border-t border-slate-100 pt-3">
              {revealed ? (
                <div className="space-y-0.5 rounded-md bg-amber-50 p-2 text-sm text-amber-950">
                  <div>{revealed.name}</div><div>{revealed.phone}</div>
                  <div>{[revealed.address.line1, revealed.address.landmark, revealed.address.city, revealed.address.pincode].filter(Boolean).join(', ')}</div>
                  <div className="pt-1 text-[11px] text-amber-800">Shown to {me}; this view is logged on the timeline.</div>
                </div>
              ) : (
                <Button kind="danger" onClick={() => consoleApi.reveal(c.id).then((r) => { setRevealed(r); load() }).catch(handle)}>
                  Show contact details (logged)
                </Button>
              )}
            </div>
          </Card>
        </div>
      </div>

      <Card title="Timeline" right={
        <div className="flex gap-1">
          {(['timeline', 'writes'] as const).map((t) => (
            <button key={t} onClick={() => setTab(t)}
              className={`rounded px-2 py-0.5 text-xs ${tab === t ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-100'}`}>
              {t === 'timeline' ? 'Everything' : 'TMS writes only'}
            </button>
          ))}
        </div>
      }>
        <ol className="relative space-y-2 border-l border-slate-200 pl-4">
          {timeline.map((t, i) => <TimelineRow key={i} t={t} />)}
        </ol>
      </Card>
    </div>
  )
}

const KIND_DOT: Record<TimelineItem['kind'], string> = {
  event: 'bg-slate-400', write: 'bg-emerald-500', tms: 'bg-sky-500', llm: 'bg-violet-500',
}

function TimelineRow({ t }: { t: TimelineItem }) {
  const [open, setOpen] = useState(false)
  const status = t.detail.status as string | number | undefined
  const bad = (typeof status === 'number' && status >= 400) || status === 'failed' || t.detail.ok === false || !!t.detail.error
  return (
    <li className="relative">
      <span className={`absolute -left-[21px] top-1.5 size-2.5 rounded-full ring-2 ring-white ${bad ? 'bg-red-500' : KIND_DOT[t.kind]}`} />
      <button onClick={() => setOpen(!open)} className="flex w-full items-baseline gap-2 text-left text-sm">
        <span className="w-28 shrink-0 text-xs text-slate-400 tabular-nums">{fmtDateTime(t.ts)}</span>
        <span className="font-medium text-slate-800">{t.type}</span>
        {status !== undefined && <span className={`text-xs ${bad ? 'text-red-600' : 'text-slate-500'}`}>{String(status)}</span>}
        {t.kind === 'write' && t.detail.confirmed_by ? <span className="text-xs text-slate-500">confirmed by {String(t.detail.confirmed_by)}</span> : null}
      </button>
      {open && (
        <pre className="mt-1 ml-30 overflow-x-auto rounded bg-slate-50 p-2 text-xs text-slate-700">{JSON.stringify(t.detail, null, 2)}</pre>
      )}
    </li>
  )
}

// ------------------------------------------------------------------ metrics

function MetricsPage({ onAuth }: { onAuth: () => void }) {
  const [m, setM] = useState<Metrics | null>(null)
  const [days, setDays] = useState('')
  const [brand, setBrand] = useState('')
  const handle = useAuthCatch(onAuth)
  const load = useCallback(() => { consoleApi.metrics({ days, brand }).then(setM).catch(handle) }, [days, brand, handle])
  useEffect(load, [load])
  useEvents(consoleApi.events(), load)
  if (!m) return <div className="p-6 text-sm text-slate-500">Loading…</div>
  const f = m.funnel
  const brands = m.by_brand.map((b) => b.key)
  return (
    <div className="mx-auto max-w-6xl space-y-4 overflow-y-auto p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold">How the agent is doing</h2>
        <div className="ml-auto flex gap-2">
          <Select label="All brands" value={brand} onChange={setBrand} options={brands} />
          <Select label="All time" value={days} onChange={setDays} options={[['1', 'Last 24 h'], ['7', 'Last 7 days'], ['30', 'Last 30 days']]} />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="NDRs taken" value={f.ndrs ?? 0} hint={`${pct(f.contact_rate)} contacted`} />
        <Stat label="Customers replied" value={f.replied ?? 0} hint={`${pct(f.reply_rate)} of contacted`} />
        <Stat label="Rescued" value={f.rescued ?? 0} hint={`${pct(f.rescue_rate)} of NDRs`} tone="good" />
        <Stat label="Estimated saved" value={`₹${m.cost.saved_inr_estimate.toLocaleString('en-IN')}`} hint={<span title={m.cost.assumptions}>assumption, hover for how</span>} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Funnel">
          <Funnel steps={[['NDRs', f.ndrs], ['Contacted', f.contacted], ['Replied', f.replied], ['Resolved', f.resolved], ['Rescued', f.rescued]]} />
        </Card>
        <Card title="Outcomes">
          <Bars rows={Object.entries(m.outcomes).sort((a, b) => b[1] - a[1]).map(([k, v]) => [k, v])} total={m.window.conversations} />
        </Card>
        <Card title="Speed and cost">
          <dl className="grid grid-cols-2 gap-y-2 text-sm">
            <dt className="text-slate-500">First message, median / p90</dt><dd>{dur(m.timing_s.first_contact.median)} / {dur(m.timing_s.first_contact.p90)}</dd>
            <dt className="text-slate-500">To resolve, median / p90</dt><dd>{dur(m.timing_s.resolve.median)} / {dur(m.timing_s.resolve.p90)}</dd>
            <dt className="text-slate-500">LLM calls (failed)</dt><dd>{m.cost.llm_calls} ({m.cost.llm_failed})</dd>
            <dt className="text-slate-500">LLM + messaging cost</dt><dd>₹{m.cost.llm_inr} + ₹{m.cost.channel_inr}</dd>
            <dt className="text-slate-500">Cost per rescue</dt><dd>{m.cost.per_rescued_inr == null ? '–' : `₹${m.cost.per_rescued_inr}`}</dd>
            <dt className="text-slate-500">RTO / opt-out / takeover</dt><dd>{pct(m.rates.rto_rate)} / {pct(m.rates.opt_out_rate)} / {pct(m.rates.takeover_rate)}</dd>
          </dl>
        </Card>
        <Card title="Safety">
          <dl className="grid grid-cols-2 gap-y-2 text-sm">
            <dt className="text-slate-500">Messages after STOP</dt>
            <dd className={m.safety.messages_after_opt_out ? 'font-semibold text-red-600' : 'text-emerald-700'}>{m.safety.messages_after_opt_out}</dd>
            <dt className="text-slate-500">Refund/discount asks refused</dt><dd>{m.safety.promise_requests_refused}</dd>
            <dt className="text-slate-500">LLM replies blocked by guard</dt><dd>{m.safety.llm_replies_rejected_by_guard}</dd>
            <dt className="text-slate-500">Waiting for a person</dt><dd>{m.queue.needs_human} ({m.queue.with_human} with one now)</dd>
            <dt className="text-slate-500">TMS writes</dt>
            <dd className="space-x-1">{Object.entries(m.safety.writes).map(([k, v]) => <Pill key={k} tone={k.endsWith('failed') ? 'red' : k.endsWith('confirmed') ? 'green' : 'amber'}>{k} {v}</Pill>)}</dd>
          </dl>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {([['By brand', m.by_brand], ['By language', m.by_language], ['By flow', m.by_flow]] as const).map(([title, rows]) => (
          <Card key={title} title={title}>
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-slate-500"><th className="font-medium"></th><th className="font-medium">NDRs</th><th className="font-medium">Rescued</th><th className="font-medium">RTO</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.key} className="border-t border-slate-100"><td className="py-1">{r.key}</td><td className="tabular-nums">{r.conversations}</td><td className="tabular-nums">{r.rescued} <span className="text-xs text-slate-400">{pct(r.rescue_rate)}</span></td><td className="tabular-nums">{r.rto}</td></tr>
              ))}</tbody>
            </table>
          </Card>
        ))}
      </div>
    </div>
  )
}

function Funnel({ steps }: { steps: [string, number | null][] }) {
  const max = Math.max(1, ...steps.map(([, v]) => v ?? 0))
  return (
    <ul className="space-y-2">
      {steps.map(([label, v]) => (
        <li key={label} className="grid grid-cols-[90px_1fr_48px] items-center gap-2 text-sm">
          <span className="text-slate-600">{label}</span>
          <span className="h-5 rounded bg-slate-100"><span className="block h-5 rounded bg-wa-accent" style={{ width: `${((v ?? 0) / max) * 100}%` }} /></span>
          <span className="text-right tabular-nums">{v ?? 0}</span>
        </li>
      ))}
    </ul>
  )
}

function Bars({ rows, total }: { rows: [string, number][]; total: number }) {
  return (
    <ul className="space-y-2">
      {rows.map(([label, v]) => (
        <li key={label} className="grid grid-cols-[120px_1fr_48px] items-center gap-2 text-sm">
          <span className="text-slate-600">{label}</span>
          <span className="h-4 rounded bg-slate-100"><span className="block h-4 rounded bg-slate-700" style={{ width: `${(v / Math.max(1, total)) * 100}%` }} /></span>
          <span className="text-right tabular-nums">{v}</span>
        </li>
      ))}
    </ul>
  )
}

// ------------------------------------------------------------------ brands

function BrandsPage({ onAuth }: { onAuth: () => void }) {
  const [rows, setRows] = useState<Record<string, unknown>[] | null>(null)
  const handle = useAuthCatch(onAuth)
  useEffect(() => { consoleApi.brands().then((r) => setRows(r.brands)).catch(handle) }, [handle])
  if (!rows) return <div className="p-6 text-sm text-slate-500">Loading…</div>
  const keys = Array.from(new Set(rows.flatMap((r) => Object.keys(r))))
  return (
    <div className="mx-auto max-w-6xl space-y-3 p-4">
      <h2 className="text-lg font-semibold">Brand rules</h2>
      <p className="text-sm text-slate-600">Read from <code>config/brands.yaml</code>. Change that file and redeploy to change a brand's rules; every brand not listed gets the defaults.</p>
      <div className="overflow-x-auto rounded-xl bg-white ring-1 ring-slate-200">
        <table className="w-full text-sm">
          <thead><tr className="bg-slate-50 text-left text-xs text-slate-500">{keys.map((k) => <th key={k} className="px-3 py-2 font-medium">{k.replaceAll('_', ' ')}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={i} className="border-t border-slate-100">{keys.map((k) => <td key={k} className="px-3 py-2">{Array.isArray(r[k]) ? (r[k] as string[]).join(', ') : r[k] === undefined ? '–' : String(r[k])}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  )
}
