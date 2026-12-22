import { useCallback, useEffect, useState } from 'react'
import { consoleApi } from '../../api/console'
import type { Metrics } from '../../api/types'
import { Card, Pill, Select, Stat } from '../../components/ui'
import { dur, pct } from '../../lib/format'
import { useEvents } from '../../lib/hooks'
import { useAuthCatch } from './Layout'

export default function MetricsPage({ onAuth }: { onAuth: () => void }) {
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

