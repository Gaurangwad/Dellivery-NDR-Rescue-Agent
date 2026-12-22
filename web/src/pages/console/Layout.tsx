import { useCallback, useState } from 'react'
import { Link, NavLink, Route, Routes } from 'react-router-dom'
import { ApiError, store } from '../../api/http'
import { Button } from '../../components/ui'
import BrandsPage from './BrandsPage'
import Inbox from './Inbox'
import MetricsPage from './MetricsPage'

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

/** Turns a 401 into the token prompt; logs anything else. */
export function useAuthCatch(onAuth: () => void) {
  return useCallback((e: unknown) => {
    if (e instanceof ApiError && e.status === 401) onAuth()
    else console.error(e)
  }, [onAuth])
}

