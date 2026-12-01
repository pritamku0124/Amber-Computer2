// Source & Verification Center: conflicts (each value with its source), compliance findings,
// missing info, supplier checks and delivery risk, all from the latest agent runs.
import { Link } from 'react-router-dom'
import { EvidenceChip, EvidenceList } from '../../components/Evidence'
import { dateOnly, label } from '../../components/format'
import { Badge, Card, EmptyState, Meter, StatusPill, Table, Td } from '../../components/ui'
import { useWorkspace } from '../workspaceContext'

export default function VerificationTab() {
  const { ws } = useWorkspace()
  const names = Object.fromEntries(ws.candidates.map((c) => [c.id, `${c.manufacturer} ${c.model_number}`]))
  const verifications = Object.values(ws.verification)
  if (!verifications.length && !Object.keys(ws.compliance).length) {
    return <EmptyState title="Not verified yet">Run the analysis to verify sources and check compliance.</EmptyState>
  }
  const conflicts = verifications.flatMap((v) => v.conflicts.map((c) => ({ v, c })))

  return (
    <div className="space-y-6">
      <Card title={`Conflicting information (${conflicts.length})`}>
        {conflicts.length === 0 ? <p className="text-sm text-slate-500">No disagreements between sources.</p> : (
          <div className="space-y-4">
            {conflicts.map(({ v, c }) => (
              <div key={`${v.product_id}-${c.attribute}`} className="rounded-lg border border-slate-200 p-4">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <Link to={`/products/${v.product_id}`} className="font-medium text-slate-800 hover:text-accent-600">{names[v.product_id]}</Link>
                  <span className="text-slate-400">·</span>
                  <span className="text-sm font-medium">{label(c.attribute)}</span>
                  <StatusPill status={c.severity} />
                </div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {c.values.map((s, i) => (
                    <div key={i} className="rounded-md bg-slate-50 p-3">
                      <div className="text-lg font-semibold tabular text-slate-900">{s.value_raw}</div>
                      <EvidenceChip e={s.evidence} />
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-xs text-slate-500">{c.note}</p>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Product verification">
        <Table head={['Product', 'Identity', 'Manufacturer', 'Missing', 'Stale prices', 'Confidence', 'Notes']}>
          {verifications.map((v) => (
            <tr key={v.product_id}>
              <Td><Link to={`/products/${v.product_id}`} className="font-medium text-accent-600 hover:underline">{names[v.product_id] ?? v.product_id}</Link></Td>
              <Td><StatusPill status={v.identity_verified ? 'verified' : 'unknown'} /> <span className="text-xs text-slate-500">model {v.model_match}</span></Td>
              <Td><StatusPill status={v.manufacturer_verified === true ? 'verified' : v.manufacturer_verified === false ? 'failed' : 'unavailable'} /></Td>
              <Td className="text-xs">{v.missing_fields.length ? v.missing_fields.map(label).join(', ') : '—'}</Td>
              <Td className="tabular">{v.stale_quotation_ids.length || '—'}</Td>
              <Td><Meter value={v.confidence} /></Td>
              <Td className="max-w-xs text-xs text-slate-500">{v.notes.slice(0, 3).map((n) => <div key={n}>{n}</div>)}</Td>
            </tr>
          ))}
        </Table>
      </Card>

      <Card title="Requirement compliance">
        <div className="space-y-4">
          {Object.values(ws.compliance).map((c) => (
            <div key={c.product_id}>
              <div className="mb-2 flex items-center gap-2">
                <span className="font-medium text-slate-800">{names[c.product_id]}</span>
                <StatusPill status={c.mandatory_passed === true ? 'eligible' : c.mandatory_passed === false ? 'rejected' : 'needs_review'} />
              </div>
              <Table head={['Requirement', 'Result', 'Value found', 'Evidence']}>
                {c.findings.map((f) => (
                  <tr key={f.requirement}>
                    <Td className="whitespace-nowrap">{f.requirement}{!f.mandatory && <Badge>optional</Badge>}</Td>
                    <Td><StatusPill status={f.status} title={f.note ?? undefined} /></Td>
                    <Td className="max-w-sm text-xs text-slate-600">{f.actual_value ?? f.note ?? '—'}</Td>
                    <Td><EvidenceList items={f.evidence} max={2} /></Td>
                  </tr>
                ))}
              </Table>
            </div>
          ))}
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Supplier checks">
          {Object.values(ws.vendors).length === 0 ? <p className="text-sm text-slate-500">No supplier checks yet.</p> : (
            <div className="space-y-4">
              {Object.values(ws.vendors).map((v) => (
                <div key={v.supplier_id} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{v.supplier_name}</span>
                    {v.needs_human_review ? <StatusPill status="needs_review" /> : <Meter value={v.reliability_score} />}
                  </div>
                  <ul className="mt-2 space-y-1 text-xs">
                    {v.checks.map((c) => (
                      <li key={c.check} className="flex gap-2">
                        <span className="w-24 shrink-0"><StatusPill status={c.status} /></span>
                        <span><strong>{label(c.check)}</strong>: <span className="text-slate-600">{c.note}</span></span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card title="Delivery risk">
          {ws.delivery.length === 0 ? <p className="text-sm text-slate-500">No delivery assessment yet.</p> : (
            <Table head={['Product · supplier', 'Lead time', 'Expected', 'Slack', 'Risk']}>
              {ws.delivery.map((d) => (
                <tr key={`${d.product_id}-${d.supplier_id}`}>
                  <Td className="text-xs">{names[d.product_id]}<div className="text-slate-500">{ws.suppliers[d.supplier_id]}</div></Td>
                  <Td className="tabular">{d.promised_delivery_days != null ? `${d.promised_delivery_days} d` : '—'}</Td>
                  <Td>{dateOnly(d.expected_delivery_date)}</Td>
                  <Td className="tabular">{d.slack_days ?? '—'}</Td>
                  <Td><StatusPill status={d.risk_level} title={d.reasons.join(' · ')} /></Td>
                </tr>
              ))}
            </Table>
          )}
          <p className="mt-3 text-xs text-slate-500">Based on suppliers' own stated lead times; not a forecast.</p>
        </Card>
      </div>
    </div>
  )
}
