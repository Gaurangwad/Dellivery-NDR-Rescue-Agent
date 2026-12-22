const IST = 'Asia/Kolkata'

export const fmtTime = (iso: string) =>
  new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: IST })
export const fmtDateTime = (iso: string) =>
  new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: IST })
export const pct = (v: number | null | undefined) => (v == null ? '–' : `${(v * 100).toFixed(v < 0.1 && v > 0 ? 1 : 0)}%`)
export const dur = (s: number | null | undefined) =>
  s == null ? '–' : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`
export const humanize = (code: string) => code.replaceAll('_', ' ').toLowerCase()
export const RESCUED = ['reattempt', 'address_updated', 'prepaid']
