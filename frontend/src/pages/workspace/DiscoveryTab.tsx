// Product Discovery screen: candidates with identity confidence + sources, plus adding sources
// (manufacturer/supplier URLs, uploaded datasheets and quotations).
import { Upload } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { sourceLabel } from '../../components/sources'
import { money } from '../../components/format'
import { Badge, Button, Card, EmptyState, ErrorBox, Meter, Table, Td } from '../../components/ui'
import { useAction } from '../../hooks/useApi'
import { api } from '../../services/api'
import { useWorkspace } from '../workspaceContext'

const field = 'w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-accent-500 focus:outline-none'

function lines(text: string) {
  return text.split(/\s+/).map((s) => s.trim()).filter((s) => /^https?:\/\//.test(s))
}

export default function DiscoveryTab() {
  const { ws, reload, requestId } = useWorkspace()
  const [mUrls, setMUrls] = useState('')
  const [sUrls, setSUrls] = useState('')
  const [kind, setKind] = useState('datasheet')
  const [supplier, setSupplier] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [uploadMsg, setUploadMsg] = useState<string[] | null>(null)
  const search = useAction()
  const upload = useAction()

  const runSearch = async () => {
    await search.run(() => api.runPipeline(requestId, { manufacturer_urls: lines(mUrls), supplier_urls: lines(sUrls) }))
    await reload()
  }
  const doUpload = async () => {
    if (!file) return
    const form = new FormData()
    form.append('file', file)
    form.append('kind', kind)
    form.append('request_id', requestId)
    if (supplier) form.append('supplier_name', supplier)
    const res = await upload.run(() => api.uploadDocument(form))
    if (res) {
      setUploadMsg([`${res.document.filename}${res.document.duplicate_upload ? ' (already uploaded)' : ''}: ` +
        Object.entries(res.saved).filter(([, v]) => v).map(([k, v]) => `${v} ${k.replace(/_/g, ' ')}`).join(', '), ...res.warnings])
      await reload()
    }
  }

  return (
    <div className="space-y-6">
      <Card title={`Candidates (${ws.candidates.length})`}>
        {ws.candidates.length === 0 ? <EmptyState title="No products found yet">Run the analysis, add URLs below, or upload a datasheet/quotation.</EmptyState> : (
          <Table head={['Product', 'Identity confidence', 'Found in', 'Specs', 'Quotes', 'Lowest quoted', 'Suppliers']}>
            {ws.candidates.map((c) => (
              <tr key={c.id} className="hover:bg-slate-50">
                <Td>
                  <Link to={`/products/${c.id}`} className="font-medium text-accent-600 hover:underline">{c.manufacturer} {c.model_number}</Link>
                  <div className="text-xs text-slate-500">{c.product_name}</div>
                  {c.is_synthetic && <Badge tone="neutral">synthetic</Badge>}
                </Td>
                <Td><Meter value={c.identity_confidence} />{!c.has_official_source && <div className="mt-1 text-xs text-amber-700">no official source</div>}</Td>
                <Td><div className="flex flex-wrap gap-1">{c.source_types.map((t) => <Badge key={t} tone={t.startsWith('manufacturer') ? 'accent' : 'neutral'}>{sourceLabel(t)}</Badge>)}</div></Td>
                <Td className="text-xs text-slate-600">{c.spec_attributes.join(', ') || '—'}</Td>
                <Td className="tabular">{c.quotation_count}</Td>
                <Td className="tabular">{money(c.lowest_unit_price, ws.request.currency)}</Td>
                <Td className="text-xs text-slate-600">{c.suppliers.join(', ') || '—'}</Td>
              </tr>
            ))}
          </Table>
        )}
        <p className="mt-3 text-xs text-slate-500">"Lowest quoted" is the supplier's unit price before GST and delivery. See Comparison for all-in costs.</p>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Search more sources">
          <div className="space-y-3">
            <label className="block text-sm">Official manufacturer product pages (one URL per line)
              <textarea rows={3} className={field} value={mUrls} onChange={(e) => setMUrls(e.target.value)} placeholder="https://manufacturer.example/products/fan-500" />
            </label>
            <label className="block text-sm">Supplier / dealer pages
              <textarea rows={3} className={field} value={sUrls} onChange={(e) => setSUrls(e.target.value)} />
            </label>
            <p className="text-xs text-slate-500">Pages are fetched politely (robots.txt respected, no logins bypassed). Hidden text and instructions inside pages are ignored.</p>
            {search.error && <ErrorBox message={search.error} />}
            <Button onClick={runSearch} busy={search.busy}>Search & re-analyse</Button>
          </div>
        </Card>

        <Card title="Upload a document">
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-sm">Type
                <select className={field} value={kind} onChange={(e) => setKind(e.target.value)}>
                  <option value="datasheet">Manufacturer datasheet (PDF)</option>
                  <option value="certificate">Certificate (PDF)</option>
                  <option value="quotation">Supplier quotation (PDF/XLSX/CSV)</option>
                  <option value="gem_export">GeM export (XLSX/CSV)</option>
                </select>
              </label>
              {kind === 'quotation' && (
                <label className="text-sm">Supplier name<input className={field} value={supplier} onChange={(e) => setSupplier(e.target.value)} /></label>
              )}
            </div>
            <input type="file" accept=".pdf,.xlsx,.csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="block w-full text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-2 file:text-sm" />
            <p className="text-xs text-slate-500">Max 15 MB. Files are checked for their real type; macros are refused.</p>
            {upload.error && <ErrorBox message={upload.error} />}
            {uploadMsg && <ul className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">{uploadMsg.map((m) => <li key={m}>• {m}</li>)}</ul>}
            <Button onClick={doUpload} busy={upload.busy} disabled={!file || (kind === 'quotation' && supplier.trim().length < 2)}>
              <Upload className="size-4" /> Upload & extract
            </Button>
          </div>
        </Card>
      </div>
    </div>
  )
}
