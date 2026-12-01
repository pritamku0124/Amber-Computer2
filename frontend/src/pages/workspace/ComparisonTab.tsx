// Product Comparison screen: all-in cost per quote, with a breakdown you can open, budget fit,
// missing charges and the assumptions the calculation made.
import { ChevronDown, ChevronRight } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { EvidenceList } from '../../components/Evidence'
import { label, money } from '../../components/format'
import { Badge, Card, EmptyState, StatusPill, Table, Td } from '../../components/ui'
import type { ComparisonRow } from '../../types/api'
import { useWorkspace } from '../workspaceContext'

function Breakdown({ row, currency }: { row: ComparisonRow; currency: string }) {
  const b = row.breakdown!
  const line = (name: string, value: number | null, sign = '+') => (
    <div className="flex justify-between gap-6"><span className="text-slate-500">{sign} {name}</span>
      <span className="tabular">{value == null ? <Badge tone="warn">unknown</Badge> : money(value, currency)}</span></div>
  )
  return (
    <div className="grid gap-6 bg-slate-50 p-4 text-sm md:grid-cols-3">
      <div className="space-y-1">
        <div className="flex justify-between"><span className="text-slate-500">Base ({b.quantity} × {money(row.unit_price, currency)}, pre-tax)</span><span className="tabular">{money(b.base_price, currency)}</span></div>
        {line('discount', b.discount, '−')}
        {line('GST', b.tax)}
        {line('delivery', b.delivery_charge)}
        {b.other_charges != null && line('other charges', b.other_charges)}
        <div className="flex justify-between border-t border-slate-200 pt-1 font-medium"><span>Total {b.is_complete ? '' : '(known so far)'}</span><span className="tabular">{money(b.total_known_cost, currency)}</span></div>
      </div>
      <div className="space-y-2 text-xs">
        {b.missing_components.length > 0 && <div className="text-amber-800"><strong>Missing:</strong> {b.missing_components.map(label).join(', ')}. Not counted as zero.</div>}
        {b.assumptions.map((a) => <div key={a} className="text-slate-600">Assumption: {a}</div>)}
        {row.notes.map((n) => <div key={n} className="text-slate-600">• {n}</div>)}
      </div>
      <EvidenceList items={row.evidence} />
    </div>
  )
}

export default function ComparisonTab() {
  const { ws } = useWorkspace()
  const [open, setOpen] = useState<string | null>(null)
  const cmp = ws.comparison
  if (!cmp) return <EmptyState title="No price comparison yet">Run the analysis to compare all-in costs.</EmptyState>
  const names = Object.fromEntries(ws.candidates.map((c) => [c.id, `${c.manufacturer} ${c.model_number}`]))
  const verdict = (pid: string) => {
    const c = ws.compliance[pid]
    return c ? (c.mandatory_passed === true ? 'eligible' : c.mandatory_passed === false ? 'rejected' : 'needs_review') : 'unknown'
  }
  const rows = [...cmp.rows].sort((a, b) => (a.rank ?? 1e9) - (b.rank ?? 1e9))

  return (
    <Card title={`All-in cost for ${cmp.quantity} units`}>
      <Table head={['', 'Rank', 'Product', 'Supplier', 'Quoted / unit', 'All-in / unit', 'Total', 'Budget', 'Compliance', 'Delivery', 'Warranty']}>
        {rows.map((r) => {
          const isOpen = open === r.quotation_id
          return (
            <Fragment key={r.quotation_id}>
              <tr className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(isOpen ? null : r.quotation_id)}>
                <Td>{r.breakdown ? (isOpen ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />) : null}</Td>
                <Td className="tabular">{r.rank ?? '—'}</Td>
                <Td><Link to={`/products/${r.product_id}`} onClick={(e) => e.stopPropagation()} className="font-medium text-accent-600 hover:underline">{names[r.product_id] ?? r.product_id}</Link></Td>
                <Td className="text-xs">{ws.suppliers[r.supplier_id] ?? r.supplier_id}{r.price_is_stale && <div><Badge tone="warn">stale price</Badge></div>}</Td>
                <Td className="tabular text-slate-500">{money(r.unit_price, cmp.currency)}</Td>
                <Td className="tabular font-medium">{r.breakdown ? money(r.breakdown.unit_cost, cmp.currency) : '—'}
                  {r.breakdown && !r.breakdown.is_complete && <div><Badge tone="warn">incomplete</Badge></div>}
                  {!r.comparable && <div><Badge tone="bad">not comparable</Badge></div>}</Td>
                <Td className="tabular">{r.breakdown ? money(r.breakdown.total_known_cost, cmp.currency) : '—'}</Td>
                <Td>{r.within_budget === true ? <StatusPill status="ok" /> : r.within_budget === false ? <Badge tone="bad">over</Badge> : <Badge>unconfirmed</Badge>}</Td>
                <Td><StatusPill status={verdict(r.product_id)} /></Td>
                <Td className="tabular">{r.delivery_days != null ? `${r.delivery_days} d` : '—'}</Td>
                <Td className="tabular">{r.warranty_months != null ? `${r.warranty_months} mo` : '—'}</Td>
              </tr>
              {isOpen && r.breakdown && <tr><td colSpan={11}><Breakdown row={r} currency={cmp.currency} /></td></tr>}
            </Fragment>
          )
        })}
      </Table>
      <div className="mt-3 space-y-1 text-xs text-slate-500">
        <p>Ranked by: complete quotes first, then fresh prices, then lowest all-in unit cost. Click a row for the breakdown.</p>
        {cmp.notes.map((n) => <p key={n}>{n}</p>)}
      </div>
    </Card>
  )
}
