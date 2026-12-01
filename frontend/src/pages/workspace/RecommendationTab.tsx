// AI Recommendation screen: status, the pick (or why there is none), score breakdown, trade-offs, evidence.
import { AlertTriangle, CheckCircle2, CircleSlash, ShieldAlert, Trophy } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { EvidenceList } from '../../components/Evidence'
import { label, money } from '../../components/format'
import { Badge, Button, Card, EmptyState, ErrorBox, Meter, StatusPill } from '../../components/ui'
import { useAction } from '../../hooks/useApi'
import { api } from '../../services/api'
import type { RankedProduct, Recommendation } from '../../types/api'
import { useWorkspace } from '../workspaceContext'

const BANNER = {
  recommended: { icon: CheckCircle2, cls: 'border-emerald-200 bg-emerald-50 text-emerald-900', text: 'Recommended: every hard requirement is confirmed with evidence.' },
  provisional: { icon: ShieldAlert, cls: 'border-amber-200 bg-amber-50 text-amber-900', text: 'Provisional: the best option has unconfirmed points. A person must review before purchasing.' },
  no_eligible_product: { icon: CircleSlash, cls: 'border-rose-200 bg-rose-50 text-rose-900', text: 'No eligible product: every candidate fails at least one hard requirement.' },
} as const

function ScoreBars({ p, weights }: { p: RankedProduct; weights: Record<string, number> }) {
  return (
    <div className="space-y-1.5">
      {Object.entries(weights).map(([c, w]) => (
        <div key={c} className="grid grid-cols-12 items-center gap-2 text-xs">
          <span className="col-span-3 text-slate-600">{label(c)}</span>
          <div className="col-span-6 h-2 overflow-hidden rounded-full bg-slate-100">
            <div className="h-full rounded-full bg-accent-500" style={{ width: `${(p.score_breakdown[c] ?? 0) * 100}%` }} />
          </div>
          <span className="col-span-3 text-right tabular text-slate-500">{(p.score_breakdown[c] ?? 0).toFixed(2)} × {w.toFixed(2)}</span>
        </div>
      ))}
    </div>
  )
}

function OptionCard({ p, rec, currency, top }: { p: RankedProduct; rec: Recommendation; currency: string; top?: boolean }) {
  return (
    <div className={`rounded-xl border p-4 ${top ? 'border-accent-400 bg-white shadow-md ring-1 ring-accent-400/30' : 'border-slate-200 bg-white'}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-xs text-slate-500">
            {top ? <Trophy className="size-4 text-accent-500" /> : <span>#{p.rank}</span>}
            <span>{p.manufacturer}</span>
          </div>
          <Link to={`/products/${p.product_id}`} className="text-lg font-semibold text-slate-900 hover:text-accent-600">{p.model_number}</Link>
          <div className="text-sm text-slate-500">{p.product_name} · from <strong className="text-slate-700">{p.supplier_name ?? p.supplier_id}</strong></div>
        </div>
        <div className="text-right">
          <div className="text-2xl font-semibold tabular text-slate-900">{p.total_score.toFixed(1)}<span className="text-sm text-slate-400">/100</span></div>
          <StatusPill status={p.compliance ?? 'unknown'} />
        </div>
      </div>
      <div className="mt-3 grid gap-2 text-sm sm:grid-cols-4">
        <div><div className="text-xs text-slate-500">Unit cost (all-in)</div><div className="font-medium tabular">{money(p.unit_cost, currency)}</div></div>
        <div><div className="text-xs text-slate-500">Total for order</div><div className="font-medium tabular">{money(p.total_cost, currency)}</div>
          {p.cost_is_complete === false && <Badge tone="warn">incomplete</Badge>}</div>
        <div><div className="text-xs text-slate-500">Warranty</div><div className="font-medium">{p.warranty_months != null ? `${p.warranty_months} months` : 'not stated'}</div></div>
        <div><div className="text-xs text-slate-500">Delivery</div><div className="font-medium">{p.delivery_days != null ? `${p.delivery_days} days` : 'not stated'}</div></div>
      </div>
      {top && <div className="mt-4"><ScoreBars p={p} weights={rec.weights} /></div>}
      <div className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
        {p.advantages.length > 0 && <ul className="space-y-1">{p.advantages.map((a) => <li key={a} className="text-emerald-700">+ {a}</li>)}</ul>}
        {p.disadvantages.length > 0 && <ul className="space-y-1">{p.disadvantages.map((a) => <li key={a} className="text-rose-700">− {a}</li>)}</ul>}
      </div>
    </div>
  )
}

export default function RecommendationTab() {
  const { ws, reload, requestId } = useWorkspace()
  const [softBudget, setSoftBudget] = useState(false)
  const action = useAction()
  const rec = ws.recommendation
  const currency = ws.request.currency

  const rerun = async () => {
    await action.run(() => api.recommend(requestId, !softBudget))
    await reload()
  }

  if (!rec) {
    return <EmptyState title="No recommendation yet">Use "Re-run analysis" to discover products and run every agent.</EmptyState>
  }
  const banner = BANNER[rec.status]
  return (
    <div className="space-y-6">
      <div className={`flex items-start gap-3 rounded-xl border p-4 ${banner.cls}`}>
        <banner.icon className="mt-0.5 size-5 shrink-0" />
        <div className="flex-1">
          <div className="font-medium">{banner.text}</div>
          {rec.recommended?.provisional_reasons.length ? (
            <ul className="mt-1 list-disc pl-5 text-sm">{rec.recommended.provisional_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          ) : null}
        </div>
        <div className="text-right text-xs">confidence<Meter value={rec.confidence} className="mt-1" /></div>
      </div>

      {rec.recommended && <OptionCard p={rec.recommended} rec={rec} currency={currency} top />}

      <Card title="Explanation" actions={
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-slate-600">
            <input type="checkbox" checked={softBudget} onChange={(e) => setSoftBudget(e.target.checked)} /> budget as soft limit
          </label>
          <Button variant="secondary" busy={action.busy} onClick={rerun}>Re-score</Button>
        </div>}>
        {action.error && <div className="mb-3"><ErrorBox message={action.error} /></div>}
        <p className="whitespace-pre-line text-sm leading-relaxed text-slate-700">{rec.explanation}</p>
        <p className="mt-3 text-xs text-slate-500">Priorities: {rec.priorities.map(label).join(' → ')} · weights {Object.entries(rec.weights).map(([k, v]) => `${k} ${v}`).join(', ')}</p>
      </Card>

      {rec.alternatives.length > 0 && (
        <div>
          <h2 className="mb-3 text-sm font-semibold text-slate-700">Alternatives</h2>
          <div className="grid gap-4 lg:grid-cols-2">{rec.alternatives.map((a) => <OptionCard key={a.product_id} p={a} rec={rec} currency={currency} />)}</div>
        </div>
      )}

      {rec.rejected.length > 0 && (
        <Card title={`Rejected (${rec.rejected.length})`}>
          <ul className="divide-y divide-slate-100">
            {rec.rejected.map((r) => (
              <li key={r.product_id} className="flex flex-wrap items-start justify-between gap-3 py-2.5 text-sm">
                <div>
                  <Link to={`/products/${r.product_id}`} className="font-medium text-slate-800 hover:text-accent-600">{r.label}</Link>
                  <ul className="mt-1 space-y-0.5 text-rose-700">{r.reasons.map((x) => <li key={x} className="flex gap-1.5"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" />{x}</li>)}</ul>
                </div>
                <span className="tabular text-slate-500">{money(r.unit_cost, currency)}/unit</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card title="Evidence behind the recommendation"><EvidenceList items={rec.evidence} max={12} /></Card>
    </div>
  )
}
