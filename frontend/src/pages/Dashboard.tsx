import { FilePlus2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { dateTime, label, money, ms } from '../components/format'
import { Button, Card, EmptyState, ErrorBox, PageHeader, Spinner, Stat, StatusPill, SyntheticNotice, Table, Td } from '../components/ui'
import { useApi } from '../hooks/useApi'
import { api } from '../services/api'

export default function Dashboard() {
  const { data, error, loading, reload } = useApi(api.dashboard)
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox message={error} onRetry={reload} />
  if (!data) return null

  const runs = data.agent_runs_24h
  const failed = runs.by_status.failed ?? 0
  const recs = data.recommendations
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Live figures from the database: every number below comes from a stored record or agent run."
        actions={<Link to="/new"><Button><FilePlus2 className="size-4" /> New request</Button></Link>} />
      {data.catalog.synthetic_products > 0 && <div className="mb-4"><SyntheticNotice /></div>}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Procurement requests" value={data.requests.total}
          hint={Object.entries(data.requests.by_status).map(([s, n]) => `${n} ${label(s).toLowerCase()}`).join(' · ') || 'none yet'} />
        <Stat label="Open human reviews" value={data.reviews.open} tone={data.reviews.open ? 'warn' : undefined}
          hint={Object.entries(data.reviews.open_by_severity).map(([s, n]) => `${n} ${s}`).join(' · ') || 'nothing waiting'} />
        <Stat label="Agent runs (24 h)" value={runs.total} tone={failed ? 'bad' : undefined}
          hint={runs.total ? `${runs.by_status.success ?? 0} success · ${runs.by_status.partial ?? 0} partial · ${failed} failed` : 'no runs yet'} />
        <Stat label="Recommendations" value={Object.values(recs).reduce((a, b) => a + b, 0)}
          hint={Object.entries(recs).map(([s, n]) => `${n} ${label(s).toLowerCase()}`).join(' · ') || 'none yet'} />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Recent requests" className="lg:col-span-2" actions={<Link to="/requests" className="text-xs text-accent-600 hover:underline">All requests</Link>}>
          {data.recent_requests.length === 0 ? (
            <EmptyState title="No procurement requests yet">Create one from a plain-English description of what you need.</EmptyState>
          ) : (
            <Table head={['Request', 'Qty', 'Budget / unit', 'Status', 'Reviews', 'Created']}>
              {data.recent_requests.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50">
                  <Td><Link to={`/requests/${r.id}`} className="font-medium text-accent-600 hover:underline">{r.product_name}</Link></Td>
                  <Td className="tabular">{r.quantity}</Td>
                  <Td className="tabular">{money(r.budget_per_unit ?? (r.total_budget ? r.total_budget / r.quantity : null), r.currency)}</Td>
                  <Td><StatusPill status={r.status} /></Td>
                  <Td>{r.open_reviews ? <StatusPill status="open" title="open reviews" /> : <span className="text-slate-400">—</span>}{r.open_reviews > 0 && <span className="ml-1 text-xs">{r.open_reviews}</span>}</Td>
                  <Td className="text-slate-500">{dateTime(r.created_at)}</Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        <div className="flex flex-col gap-6">
          <Card title="Catalogue">
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <dt className="text-slate-500">Products</dt><dd className="text-right tabular">{data.catalog.products}</dd>
              <dt className="text-slate-500">Suppliers</dt><dd className="text-right tabular">{data.catalog.suppliers}</dd>
              <dt className="text-slate-500">Price observations</dt><dd className="text-right tabular">{data.catalog.price_observations}</dd>
              <dt className="text-slate-500">Synthetic products</dt><dd className="text-right tabular">{data.catalog.synthetic_products}</dd>
            </dl>
          </Card>
          <Card title="Agent response times (all runs)">
            {data.agent_performance.length === 0 ? <p className="text-sm text-slate-500">No agent runs yet.</p> : (
              <ul className="space-y-1.5 text-sm">
                {data.agent_performance.map((a) => (
                  <li key={a.agent} className="flex justify-between gap-2">
                    <span className="text-slate-600">{label(a.agent)}</span>
                    <span className="tabular text-slate-500">{a.runs} runs · avg {ms(a.avg_ms)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="MCP (Amber)">
            <p className="text-sm text-slate-600">
              {data.mcp_calls.total} tool call(s) · {(data.mcp_calls.by_status.error ?? 0) + (data.mcp_calls.by_status.crash ?? 0)} error(s)
            </p>
            <Link to="/mcp" className="mt-2 inline-block text-xs text-accent-600 hover:underline">Connection & tool status</Link>
          </Card>
        </div>
      </div>
    </>
  )
}
