import { FilePlus2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { dateOnly, dateTime, money } from '../components/format'
import { Button, Card, EmptyState, ErrorBox, PageHeader, Spinner, StatusPill, Table, Td } from '../components/ui'
import { useApi } from '../hooks/useApi'
import { api } from '../services/api'

export default function Requests() {
  const { data, error, loading, reload } = useApi(api.listRequests)
  return (
    <>
      <PageHeader title="Procurement requests" subtitle="Each request has its own workspace: discovery, verification, comparison and recommendation."
        actions={<Link to="/new"><Button><FilePlus2 className="size-4" /> New request</Button></Link>} />
      <Card>
        {loading && !data ? <Spinner /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data?.length ? (
          <EmptyState title="No requests yet"><Link to="/new" className="text-accent-600 hover:underline">Create the first one.</Link></EmptyState>
        ) : (
          <Table head={['Product', 'Qty', 'Budget / unit', 'Deadline', 'Candidates', 'Open reviews', 'Status', 'Created']}>
            {data.map((r) => (
              <tr key={r.id} className="hover:bg-slate-50">
                <Td><Link to={`/requests/${r.id}`} className="font-medium text-accent-600 hover:underline">{r.product_name}</Link>
                  <div className="font-mono text-xs text-slate-400">{r.id}</div></Td>
                <Td className="tabular">{r.quantity}</Td>
                <Td className="tabular">{money(r.budget_per_unit ?? (r.total_budget ? r.total_budget / r.quantity : null), r.currency)}</Td>
                <Td>{dateOnly(r.delivery_deadline)}</Td>
                <Td className="tabular">{r.candidate_count}</Td>
                <Td className="tabular">{r.open_reviews || '—'}</Td>
                <Td><StatusPill status={r.status} /></Td>
                <Td className="text-slate-500">{dateTime(r.created_at)}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  )
}
