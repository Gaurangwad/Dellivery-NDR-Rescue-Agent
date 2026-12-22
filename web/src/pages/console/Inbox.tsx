import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { consoleApi } from '../../api/console'
import type { ConvList } from '../../api/types'
import { Button, Pill, Select, StateBadge } from '../../components/ui'
import { RESCUED, fmtDateTime, humanize } from '../../lib/format'
import { useEvents } from '../../lib/hooks'
import Detail from './Detail'
import { useAuthCatch } from './Layout'

const STATES = ['OPENED', 'COLLECTING', 'CONFIRMING', 'EXECUTING', 'HUMAN', 'RESOLVED', 'RTO_CONFIRMED', 'OPTED_OUT', 'CLOSED_NO_REPLY', 'CLOSED_ABUSE']
const OUTCOMES = ['reattempt', 'address_updated', 'prepaid', 'rto', 'opted_out', 'no_reply']
const REASONS = ['CUSTOMER_NOT_REACHABLE', 'ADDRESS_ISSUE', 'COD_NOT_READY', 'CUSTOMER_REFUSED', 'FUTURE_DELIVERY_REQUESTED']

export default function Inbox({ onAuth }: { onAuth: () => void }) {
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
  useEvents(consoleApi.events(), load)  // any change can reorder or refilter the list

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
            <Select label="State" value={filters.state} onChange={(v) => set('state', v)} options={STATES.map((s) => [s, humanize(s)])} />
            <Select label="Outcome" value={filters.outcome} onChange={(v) => set('outcome', v)} options={OUTCOMES} />
            <Select label="Brand" value={filters.brand} onChange={(v) => set('brand', v)} options={data?.facets.brands ?? []} />
            <Select label="Reason" value={filters.reason} onChange={(v) => set('reason', v)} options={(data?.facets.reasons ?? []).map((r) => [r, humanize(r)])} />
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
                  <span className="text-xs text-slate-500">{humanize(c.reason_code)} · {c.language} · ₹{c.cod_amount}</span>
                  {c.outcome && c.outcome !== 'opted_out' && <Pill tone={RESCUED.includes(c.outcome) ? 'green' : 'slate'}>{c.outcome}</Pill>}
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
            options={REASONS.map((r) => [r, humanize(r)])} />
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

