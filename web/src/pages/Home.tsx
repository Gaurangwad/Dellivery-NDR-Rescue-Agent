import { Link } from 'react-router-dom'

export default function Home() {
  return (
    <div className="grid min-h-full place-items-center p-6">
      <div className="max-w-lg text-center">
        <div className="mx-auto mb-4 grid size-12 place-items-center rounded-2xl bg-wa-header text-white">
          <svg viewBox="0 0 32 32" className="size-7"><path d="M8 12.5 16 8l8 4.5v8L16 25l-8-4.5z M8 12.5 16 17l8-4.5M16 17v8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"/></svg>
        </div>
        <h1 className="text-2xl font-semibold">Dellivery NDR Rescue Agent</h1>
        <p className="mt-2 text-slate-600">
          Reaches customers after a failed cash-on-delivery attempt, in their language, settles the next step and
          writes it back to the TMS.
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <Link to="/console" className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700">Open the ops console</Link>
        </div>
        <p className="mt-4 text-xs text-slate-500">Customers reach their chat through a link of the form /chat/&lt;conversation&gt;.</p>
      </div>
    </div>
  )
}
