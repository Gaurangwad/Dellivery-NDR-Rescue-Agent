import type { ReactNode } from 'react'

const STATE_STYLE: Record<string, string> = {
  OPENED: 'bg-sky-50 text-sky-700 ring-sky-200',
  COLLECTING: 'bg-sky-50 text-sky-700 ring-sky-200',
  CONFIRMING: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
  EXECUTING: 'bg-violet-50 text-violet-700 ring-violet-200',
  RESOLVED: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  RTO_CONFIRMED: 'bg-slate-100 text-slate-700 ring-slate-300',
  OPTED_OUT: 'bg-zinc-100 text-zinc-600 ring-zinc-300',
  CLOSED_ABUSE: 'bg-rose-50 text-rose-700 ring-rose-200',
  CLOSED_NO_REPLY: 'bg-amber-50 text-amber-800 ring-amber-200',
  HUMAN: 'bg-orange-50 text-orange-700 ring-orange-200',
}

export function StateBadge({ state }: { state: string }) {
  return (
    <span className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${STATE_STYLE[state] ?? 'bg-slate-50 text-slate-600 ring-slate-200'}`}>
      {state.replaceAll('_', ' ').toLowerCase()}
    </span>
  )
}

export function Pill({ children, tone = 'slate' }: { children: ReactNode; tone?: 'slate' | 'red' | 'green' | 'amber' }) {
  const t = {
    slate: 'bg-slate-100 text-slate-600',
    red: 'bg-red-100 text-red-700',
    green: 'bg-emerald-100 text-emerald-700',
    amber: 'bg-amber-100 text-amber-800',
  }[tone]
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${t}`}>{children}</span>
}

export function Button({
  children, onClick, kind = 'secondary', disabled, type = 'button', title,
}: {
  children: ReactNode; onClick?: () => void; kind?: 'primary' | 'secondary' | 'danger'; disabled?: boolean
  type?: 'button' | 'submit'; title?: string
}) {
  const k = {
    primary: 'bg-slate-900 text-white hover:bg-slate-700',
    secondary: 'bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50',
    danger: 'bg-white text-red-700 ring-1 ring-inset ring-red-200 hover:bg-red-50',
  }[kind]
  return (
    <button type={type} onClick={onClick} disabled={disabled} title={title}
      className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${k}`}>
      {children}
    </button>
  )
}

export function Select({ value, onChange, options, label }: {
  value: string; onChange: (v: string) => void; options: (string | [string, string])[]; label: string
}) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}
      className="rounded-md border-0 bg-white py-1.5 pr-7 pl-2 text-sm text-slate-700 ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-slate-500">
      <option value="">{label}</option>
      {options.map((o) => {
        const [v, l] = Array.isArray(o) ? o : [o, o]
        return <option key={v} value={v}>{l}</option>
      })}
    </select>
  )
}

export function Card({ title, children, right }: { title?: ReactNode; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded-xl bg-white ring-1 ring-slate-200">
      {title && (
        <header className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
          <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
          {right}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  )
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: 'good' | 'bad' }) {
  return (
    <div className="rounded-xl bg-white p-4 ring-1 ring-slate-200">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${tone === 'bad' ? 'text-red-600' : tone === 'good' ? 'text-emerald-700' : 'text-slate-900'}`}>{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500">{hint}</div>}
    </div>
  )
}

export const pct = (v: number | null | undefined) => (v == null ? '–' : `${(v * 100).toFixed(v < 0.1 && v > 0 ? 1 : 0)}%`)
export const dur = (s: number | null | undefined) =>
  s == null ? '–' : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`
