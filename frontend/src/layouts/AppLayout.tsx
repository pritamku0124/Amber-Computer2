import { Activity, ClipboardCheck, FilePlus2, LayoutDashboard, ListChecks, PlugZap, ScrollText } from 'lucide-react'
import { useEffect, useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { cx } from '../components/cx'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/new', label: 'New request', icon: FilePlus2 },
  { to: '/requests', label: 'Requests', icon: ListChecks },
  { to: '/reviews', label: 'Human review', icon: ClipboardCheck },
  { to: '/logs', label: 'Agent logs', icon: ScrollText },
  { to: '/mcp', label: 'MCP & tools', icon: PlugZap },
]

type Health = { status: string; llm_provider: string; search_provider: string; database: string }

function useHealth() {
  const [health, setHealth] = useState<Health | null | 'down'>(null)
  useEffect(() => {
    const check = () =>
      fetch('/health')
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then(setHealth)
        .catch(() => setHealth('down'))
    check()
    const id = setInterval(check, 30_000)
    return () => clearInterval(id)
  }, [])
  return health
}

export default function AppLayout() {
  const health = useHealth()
  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col bg-navy-900 text-slate-300 md:flex">
        <div className="flex items-center gap-2 px-5 py-5">
          <div className="grid size-8 place-items-center rounded-lg bg-gradient-to-br from-accent-500 to-cyan-400 text-sm font-bold text-white">PI</div>
          <div>
            <div className="text-sm font-semibold text-white">Procurement</div>
            <div className="text-xs text-slate-400">Intelligence</div>
          </div>
        </div>
        <nav className="flex flex-1 flex-col gap-0.5 px-3">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => cx('flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition',
                isActive ? 'bg-navy-700 text-white' : 'hover:bg-navy-800 hover:text-white')}>
              <Icon className="size-4" /> {label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-navy-700 px-5 py-4 text-xs">
          <div className="flex items-center gap-2">
            <Activity className={cx('size-3.5', health === 'down' ? 'text-rose-400' : health ? 'text-emerald-400' : 'text-slate-500')} />
            {health === 'down' ? 'API unreachable' : health ? 'API connected' : 'Checking API…'}
          </div>
          {health && health !== 'down' && (
            <div className="mt-1 text-slate-500">LLM: {health.llm_provider} · search: {health.search_provider}</div>
          )}
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* compact top nav for small screens */}
        <nav className="flex gap-1 overflow-x-auto bg-navy-900 px-3 py-2 md:hidden">
          {NAV.map(({ to, label, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => cx('whitespace-nowrap rounded-md px-3 py-1.5 text-xs', isActive ? 'bg-navy-700 text-white' : 'text-slate-300')}>
              {label}
            </NavLink>
          ))}
        </nav>
        {health === 'down' && (
          <div className="bg-rose-600 px-6 py-2 text-sm text-white">
            The backend API is not reachable. Start it with <code className="font-mono">python -m uvicorn backend.app.main:app</code>.
          </div>
        )}
        <main className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden px-4 py-6 sm:px-8">
          <div className="mx-auto max-w-7xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
