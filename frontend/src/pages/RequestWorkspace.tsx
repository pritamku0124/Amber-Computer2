// Loads ONE request's workspace (candidates + latest result of every agent) and shares it with the tabs.
import { ArrowLeft, Play, RefreshCw } from 'lucide-react'
import { Link, NavLink, Outlet, useParams } from 'react-router-dom'
import { dateOnly, label, money } from '../components/format'
import { cx } from '../components/cx'
import { Badge, Button, ErrorBox, Spinner, StatusPill, SyntheticNotice } from '../components/ui'
import { useAction, useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { WorkspaceCtx } from './workspaceContext'


const TABS = [
  { to: 'recommendation', label: 'AI recommendation' },
  { to: 'discovery', label: 'Product discovery' },
  { to: 'verification', label: 'Sources & verification' },
  { to: 'comparison', label: 'Comparison' },
]

export default function RequestWorkspace() {
  const { id = '' } = useParams()
  const { data: ws, error, loading, reload } = useApi(() => api.workspace(id), id)
  const rerun = useAction()

  if (loading && !ws) return <Spinner label="Loading request…" />
  if (error) return <ErrorBox message={error} onRetry={reload} />
  if (!ws) return null
  const r = ws.request
  const budget = r.budget_per_unit ?? (r.total_budget ? r.total_budget / r.quantity : null)

  return (
    <>
      <Link to="/requests" className="mb-3 inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-700"><ArrowLeft className="size-3" /> Requests</Link>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-semibold text-slate-900">{r.quantity} × {r.product_name}</h1>
            <StatusPill status={ws.status} />
          </div>
          <div className="mt-2 flex flex-wrap gap-2 text-xs">
            <Badge>budget {money(budget, r.currency)}/unit</Badge>
            {r.min_warranty_months != null && <Badge>warranty ≥ {r.min_warranty_months} months</Badge>}
            {r.requirements.filter((q) => q.attribute !== 'warranty_months').map((q, i) => (
              <Badge key={i} tone={q.mandatory ? 'info' : 'neutral'}>{label(q.attribute)} {q.operator} {String(q.value)}{q.unit ? ` ${q.unit}` : ''}</Badge>
            ))}
            {r.delivery_deadline && <Badge>deadline {dateOnly(r.delivery_deadline)}</Badge>}
            <Badge tone="accent">priority: {r.priorities.map(label).join(' → ')}</Badge>
          </div>
          {r.raw_text && <p className="mt-2 max-w-3xl text-sm italic text-slate-500">"{r.raw_text}"</p>}
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={reload}><RefreshCw className="size-4" /> Refresh</Button>
          <Button busy={rerun.busy} onClick={async () => { await rerun.run(() => api.runPipeline(id)); await reload() }}>
            <Play className="size-4" /> Re-run analysis
          </Button>
        </div>
      </div>
      {rerun.error && <div className="mb-4"><ErrorBox message={rerun.error} /></div>}
      {ws.candidates.some((c) => c.is_synthetic) && <div className="mb-4"><SyntheticNotice /></div>}
      {ws.open_reviews.length > 0 && (
        <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900">
          {ws.open_reviews.length} open review item(s) for this request.{' '}
          <Link to={`/reviews?request=${id}`} className="font-medium underline">Review them</Link>
        </div>
      )}

      <nav className="mb-5 flex gap-1 overflow-x-auto border-b border-slate-200">
        {TABS.map((t) => (
          <NavLink key={t.to} to={t.to} className={({ isActive }) => cx('whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium',
            isActive ? 'border-accent-500 text-accent-600' : 'border-transparent text-slate-500 hover:text-slate-700')}>
            {t.label}
          </NavLink>
        ))}
      </nav>
      <Outlet context={{ ws, reload, requestId: id } satisfies WorkspaceCtx} />
    </>
  )
}
