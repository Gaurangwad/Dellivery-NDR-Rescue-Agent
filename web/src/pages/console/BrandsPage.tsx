import { useEffect, useState } from 'react'
import { consoleApi } from '../../api/console'
import { useAuthCatch } from './Layout'

export default function BrandsPage({ onAuth }: { onAuth: () => void }) {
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
