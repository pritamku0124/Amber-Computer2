// Human Review Center: everything the agents escalated. A person records a decision with their name
// and a reason. Decisions are final (the API refuses to overwrite them) and kept as an audit trail.
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { dateTime, label } from '../components/format'
import { Badge, Button, Card, EmptyState, ErrorBox, PageHeader, Spinner, StatusPill } from '../components/ui'
import { useAction, useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { Review } from '../types/api'

const SEVERITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3 }
const field = 'w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-accent-500 focus:outline-none'

type ConflictValue = { value: string; source: string; url?: string; document?: string; page?: number }

function conflictValues(r: Review): ConflictValue[] {
  const values = r.details.values as ConflictValue[] | undefined
  return Array.isArray(values) ? values : []
}

/** For a product conflict, the reviewer can say which source value is correct; the next analysis uses it. */
function ConflictChoice({ r, chosen, onChoose }: { r: Review; chosen: string | null; onChoose: (v: string | null) => void }) {
  const values = conflictValues(r)
  if (!values.length) return null
  const decidable = r.status === 'open' && r.reason === 'conflicting_specifications' && r.entity_type === 'product'
  const confirmed = r.details.confirmed_value as string | undefined
  return (
    <fieldset className="mt-2">
      {decidable && <legend className="mb-1 text-xs text-slate-500">Which value is correct? (optional: the next analysis will use it)</legend>}
      <div className="flex flex-wrap gap-2">
        {values.map((v, i) => {
          const label = `${v.value} · ${v.source}${v.page ? ` p.${v.page}` : ''}`
          const selected = decidable ? chosen === v.value : confirmed === v.value
          return decidable ? (
            <label key={i} className={`flex cursor-pointer items-center gap-1.5 rounded-md px-2 py-1 text-xs ring-1 ring-inset ${selected ? 'bg-accent-600 text-white ring-accent-600' : 'bg-slate-50 ring-slate-200 hover:bg-slate-100'}`}>
              <input type="radio" name={`choice-${r.id}`} className="sr-only" checked={selected} onChange={() => onChoose(v.value)} />
              <strong>{v.value}</strong> <span className={selected ? 'text-white/80' : 'text-slate-500'}>{label.slice(v.value.length)}</span>
            </label>
          ) : (
            <span key={i} className={`rounded-md px-2 py-1 text-xs ${selected ? 'bg-emerald-100 text-emerald-800 ring-1 ring-emerald-300' : 'bg-slate-100'}`}>
              <strong>{v.value}</strong>{label.slice(v.value.length)}{selected && ' ✓ confirmed'}
            </span>
          )
        })}
        {decidable && chosen && <button className="text-xs text-slate-500 underline" onClick={() => onChoose(null)}>clear</button>}
      </div>
    </fieldset>
  )
}

function ReviewItem({ r, onDone }: { r: Review; onDone: () => void }) {
  const [reviewer, setReviewer] = useState(() => {
    try {
      return localStorage.getItem('reviewer') ?? ''
    } catch {
      return ''
    }
  })
  const [note, setNote] = useState('')
  const [chosen, setChosen] = useState<string | null>(null)
  const action = useAction()
  const decide = async (decision: 'approved' | 'rejected' | 'resolved') => {
    try {
      localStorage.setItem('reviewer', reviewer)  // convenience only; may be unavailable
    } catch { /* ignore */ }
    const confirmed = decision === 'rejected' ? undefined : chosen ?? undefined
    const res = await action.run(() => api.decideReview(r.id, decision, reviewer, note, confirmed))
    if (res) onDone()
  }
  const ready = reviewer.trim().length >= 2 && note.trim().length >= 3
  return (
    <li className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={r.severity} />
        <Badge tone="info">{label(r.reason)}</Badge>
        <Badge>{r.entity_type}</Badge>
        {r.request_id && <Link to={`/requests/${r.request_id}`} className="text-xs text-accent-600 hover:underline">open request</Link>}
        <span className="ml-auto text-xs text-slate-400">{dateTime(r.created_at)}</span>
      </div>
      <p className="mt-2 text-sm text-slate-800">{r.description}</p>
      <ConflictChoice r={r} chosen={chosen} onChoose={setChosen} />
      {r.status === 'open' ? (
        <div className="mt-3 grid gap-2 sm:grid-cols-12">
          <input className={`${field} sm:col-span-4 lg:col-span-3`} placeholder="Your name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
          <input className={`${field} sm:col-span-8 lg:col-span-5`} placeholder="Decision note (what you checked)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex flex-wrap gap-2 sm:col-span-12 lg:col-span-4">
            <Button variant="success" disabled={!ready} busy={action.busy} onClick={() => decide('approved')}>Approve</Button>
            <Button variant="secondary" disabled={!ready} busy={action.busy} onClick={() => decide('resolved')}>Resolved</Button>
            <Button variant="danger" disabled={!ready} busy={action.busy} onClick={() => decide('rejected')}>Reject</Button>
          </div>
          {action.error && <div className="sm:col-span-12"><ErrorBox message={action.error} /></div>}
        </div>
      ) : (
        <p className="mt-2 text-xs text-slate-500"><StatusPill status={r.status} /> {r.resolution_note} · {dateTime(r.resolved_at)}</p>
      )}
      {r.status === 'open' && chosen && <p className="mt-2 text-xs text-accent-600">Approving or resolving will confirm {chosen}; re-run the analysis to apply it.</p>}
    </li>
  )
}

export default function ReviewCenter() {
  const [params] = useSearchParams()
  const requestId = params.get('request') ?? undefined
  const [status, setStatus] = useState('open')
  const { data, error, loading, reload } = useApi(() => api.reviews(status, requestId), `${status}|${requestId ?? ''}`)
  const sorted = [...(data ?? [])].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])

  return (
    <>
      <PageHeader title="Human review center"
        subtitle={requestId ? <>Items for request <span className="font-mono">{requestId}</span> · <Link to="/reviews" className="text-accent-600 hover:underline">show all</Link></> :
          'Conflicts, unknown models, unverified suppliers, missing data, stale prices and uncertain recommendations wait here for a person. Confirmed values and approved suppliers are used the next time an analysis runs.'}
        actions={
          <select className="rounded-lg border border-slate-300 px-3 py-2 text-sm" value={status} onChange={(e) => setStatus(e.target.value)}>
            {['open', 'approved', 'resolved', 'rejected', 'all'].map((s) => <option key={s}>{s}</option>)}
          </select>} />
      {loading && !data ? <Spinner /> : error ? <ErrorBox message={error} onRetry={reload} /> : sorted.length === 0 ? (
        <Card><EmptyState title={status === 'open' ? 'Nothing waiting for review' : `No ${status} items`} /></Card>
      ) : (
        <ul className="space-y-3">{sorted.map((r) => <ReviewItem key={r.id} r={r} onDone={reload} />)}</ul>
      )}
    </>
  )
}
