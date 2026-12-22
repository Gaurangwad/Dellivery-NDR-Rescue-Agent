import { useState } from 'react'
import type { TimelineItem } from '../../api/types'
import { fmtDateTime } from '../../lib/format'

const KIND_DOT: Record<TimelineItem['kind'], string> = {
  event: 'bg-slate-400', write: 'bg-emerald-500', tms: 'bg-sky-500', llm: 'bg-violet-500',
}

function Row({ t }: { t: TimelineItem }) {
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


export default function Timeline({ items }: { items: TimelineItem[] }) {
  return (
    <ol className="relative space-y-2 border-l border-slate-200 pl-4">
      {items.map((t, i) => <Row key={`${t.ts}-${i}`} t={t} />)}
    </ol>
  )
}
