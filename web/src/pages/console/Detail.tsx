import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { consoleApi } from '../../api/console'
import { store } from '../../api/http'
import type { ConvDetail, Revealed } from '../../api/types'
import { Button, Card, Pill, StateBadge } from '../../components/ui'
import { fmtTime, humanize } from '../../lib/format'
import { touches, useEvents } from '../../lib/hooks'
import { useAuthCatch } from './Layout'
import Timeline from './Timeline'

export default function Detail({ id, onAuth }: { id: string; onAuth: () => void }) {
  const [d, setD] = useState<ConvDetail | null>(null)
  const [revealed, setRevealed] = useState<Revealed | null>(null)
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  const [tab, setTab] = useState<'timeline' | 'writes'>('timeline')
  const handle = useAuthCatch(onAuth)
  const load = useCallback(() => { consoleApi.get(id).then(setD).catch(handle) }, [id, handle])
  useEffect(() => { setD(null); setRevealed(null); setErr(''); load() }, [load])
  useEvents(consoleApi.events(), (ev) => { if (touches(ev, id)) load() })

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
                ['Reason', humanize(String(d.shipment.reason_code))],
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
        <Timeline items={timeline} />
      </Card>
    </div>
  )
}
