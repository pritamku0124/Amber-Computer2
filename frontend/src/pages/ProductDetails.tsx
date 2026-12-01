// Product Details: every stored value with its own source, grouped by attribute, plus price history.
import { ArrowLeft } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { EvidenceChip, EvidenceList } from '../components/Evidence'
import { dateOnly, dateTime, label, money } from '../components/format'
import { Badge, Card, ErrorBox, PageHeader, Spinner, SyntheticNotice, Table, Td } from '../components/ui'
import { useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { SourcedSpec } from '../types/api'

export default function ProductDetails() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const { data: p, error, loading, reload } = useApi(() => api.product(id), id)
  if (loading && !p) return <Spinner />
  if (error) return <ErrorBox message={error} onRetry={reload} />
  if (!p) return null

  const groups = p.specifications.reduce<Record<string, SourcedSpec[]>>((acc, s) => {
    (acc[s.attribute] ??= []).push(s)
    return acc
  }, {})
  return (
    <>
      <button onClick={() => navigate(-1)} className="mb-3 inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-700"><ArrowLeft className="size-3" /> Back</button>
      <PageHeader title={`${p.manufacturer} ${p.model_number}`} subtitle={p.product_name}
        actions={p.datasheet_url && /^https?:\/\//.test(p.datasheet_url) && !new URL(p.datasheet_url).hostname.endsWith('.invalid') ? (
          <a href={p.datasheet_url} target="_blank" rel="noopener noreferrer" className="text-sm text-accent-600 hover:underline">Datasheet ↗</a>) : undefined} />
      {p.is_synthetic && <div className="mb-4"><SyntheticNotice /></div>}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Specifications (every value keeps its own source)" className="lg:col-span-2">
          <Table head={['Attribute', 'Value', 'Source']}>
            {Object.entries(groups).map(([attr, specs]) => {
              const distinct = new Set(specs.map((s) => s.numeric_value ?? s.value)).size > 1
              return specs.map((s, i) => (
                <tr key={`${attr}-${i}`} className={distinct ? 'bg-amber-50/60' : undefined}>
                  <Td className="font-medium">{i === 0 ? label(attr) : ''}{i === 0 && distinct && <div><Badge tone="warn">sources disagree</Badge></div>}</Td>
                  <Td className="tabular">{s.value}{s.numeric_value != null && s.unit && <span className="ml-1 text-xs text-slate-400">({s.numeric_value} {s.unit})</span>}</Td>
                  <Td><EvidenceChip e={s.source} /></Td>
                </tr>
              ))
            })}
          </Table>
        </Card>
        <Card title="Where this product was found"><EvidenceList items={p.product_sources} max={10} /></Card>
      </div>

      <Card title="Price observations (history is never overwritten)" className="mt-6">
        <Table head={['Supplier', 'Unit price', 'GST', 'Delivery charge', 'Lead time', 'Warranty', 'Valid until', 'Observed', 'Source']}>
          {p.quotations.map((q) => (
            <tr key={q.quotation_id}>
              <Td>{q.supplier}</Td>
              <Td className="tabular">{money(q.unit_price, q.currency)}</Td>
              <Td className="text-xs">{q.price_includes_tax ? 'included' : q.tax_rate_percent != null ? `${q.tax_rate_percent}% extra` : <Badge tone="warn">unknown</Badge>}</Td>
              <Td className="tabular">{q.delivery_charge != null ? money(q.delivery_charge, q.currency) : <Badge tone="warn">unknown</Badge>}</Td>
              <Td>{q.delivery_days != null ? `${q.delivery_days} days` : '—'}</Td>
              <Td>{q.warranty_months != null ? `${q.warranty_months} months` : '—'}</Td>
              <Td>{dateOnly(q.valid_until)}</Td>
              <Td className="text-xs text-slate-500">{dateTime(q.observed_at)}</Td>
              <Td><EvidenceChip e={q.source} /></Td>
            </tr>
          ))}
        </Table>
        {p.quotations.length === 0 && <p className="text-sm text-slate-500">No prices on file.</p>}
      </Card>
      <p className="mt-4 text-xs text-slate-400">Product id <span className="font-mono">{p.product_id}</span> · <Link to="/requests" className="hover:underline">requests</Link></p>
    </>
  )
}
