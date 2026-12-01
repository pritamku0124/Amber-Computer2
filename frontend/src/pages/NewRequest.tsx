// Step 1: describe the need in plain English -> the backend parses it.
// Step 2: review/edit every parsed field (nothing is submitted blindly) -> save and run all agents.
import { Plus, Sparkles, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { label } from '../components/format'
import { Badge, Button, Card, ErrorBox, PageHeader } from '../components/ui'
import { useAction } from '../hooks/useApi'
import { api } from '../services/api'
import type { Operator, ParsedRequest, Priority, ProcurementRequest, Requirement } from '../types/api'

const EXAMPLE = 'I need 100 industrial fans with a minimum 5-star energy rating, at least 3 years of warranty and a budget of ₹2,000 per unit.'
const PRIORITIES: Priority[] = ['best_value', 'lowest_price', 'best_performance', 'longest_warranty', 'fastest_delivery']
const OPERATORS: Operator[] = ['>=', '<=', '==', '!=', 'contains']
const ATTRIBUTES = ['energy_star_rating', 'warranty_months', 'power', 'speed', 'sweep_size', 'air_delivery', 'voltage', 'weight', 'ip_rating']

const field = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-accent-500 focus:outline-none focus:ring-2 focus:ring-accent-500/20'

function blankRequest(): ProcurementRequest {
  return { id: '', product_name: '', quantity: 1, currency: 'INR', requirements: [], priorities: ['best_value'] }
}

export default function NewRequest() {
  const navigate = useNavigate()
  const [text, setText] = useState(EXAMPLE)
  const [parsed, setParsed] = useState<ParsedRequest | null>(null)
  const [req, setReq] = useState<ProcurementRequest | null>(null)
  const [budgetHard, setBudgetHard] = useState(true)
  const parseAction = useAction()
  const runAction = useAction()

  const parse = async () => {
    const result = await parseAction.run(() => api.parseRequest(text))
    if (!result) return
    setParsed(result)
    setReq(result.request ?? { ...blankRequest(), raw_text: text })
  }

  const update = (patch: Partial<ProcurementRequest>) => setReq((r) => (r ? { ...r, ...patch } : r))
  const updateReq = (i: number, patch: Partial<Requirement>) =>
    update({ requirements: req!.requirements.map((r, j) => (j === i ? { ...r, ...patch } : r)) })

  const submit = async () => {
    if (!req) return
    const result = await runAction.run(async () => {
      // A fresh id each submit; the server rejects an id it has already seen.
      const { id: _old, ...rest } = req
      void _old
      const created = await api.createRequest(rest as ProcurementRequest)
      await api.runPipeline(created.id, { budget_is_hard_limit: budgetHard })
      return created
    })
    if (result) navigate(`/requests/${result.id}/recommendation`)
  }

  return (
    <>
      <PageHeader title="New procurement request" subtitle="Describe what you need; then check every field before the agents run." />
      <div className="grid gap-6 lg:grid-cols-5">
        <Card title="1 · Describe the requirement" className="lg:col-span-2">
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={7} maxLength={5000} className={field}
            placeholder="e.g. 50 exhaust fans, at least 80 W, total budget Rs 1.5 lakh, delivered to Pune within 30 days" />
          <div className="mt-3 flex items-center justify-between">
            <span className="text-xs text-slate-400">{text.length}/5000</span>
            <Button onClick={parse} busy={parseAction.busy} disabled={text.trim().length < 5}><Sparkles className="size-4" /> Parse</Button>
          </div>
          {parseAction.error && <div className="mt-3"><ErrorBox message={parseAction.error} /></div>}
          {parsed && (
            <div className="mt-4 space-y-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={parsed.request ? 'good' : 'warn'}>{parsed.request ? 'understood' : 'incomplete'}</Badge>
                <Badge>method: {parsed.method}</Badge>
                <Badge tone="info">confidence {Math.round(parsed.confidence * 100)}%</Badge>
              </div>
              {parsed.missing_fields.length > 0 && (
                <p className="text-amber-700">Could not find: {parsed.missing_fields.map(label).join(', ')}. Fill them in on the right.</p>
              )}
              {parsed.llm_fields.length > 0 && <p className="text-slate-500">Filled by the LLM (please check): {parsed.llm_fields.join(', ')}</p>}
              {parsed.notes.map((n) => <p key={n} className="text-xs text-slate-500">• {n}</p>)}
            </div>
          )}
        </Card>

        <Card title="2 · Check and complete" className="lg:col-span-3">
          {!req ? <p className="text-sm text-slate-500">Parse a description first. You can then edit every field.</p> : (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-sm">Product<input className={field} value={req.product_name} onChange={(e) => update({ product_name: e.target.value })} /></label>
                <label className="text-sm">Quantity<input type="number" min={1} className={field} value={req.quantity} onChange={(e) => update({ quantity: Number(e.target.value) })} /></label>
                <label className="text-sm">Budget per unit (₹)<input type="number" min={0} className={field} value={req.budget_per_unit ?? ''}
                  onChange={(e) => update({ budget_per_unit: e.target.value ? Number(e.target.value) : null })} /></label>
                <label className="text-sm">…or total budget (₹)<input type="number" min={0} className={field} value={req.total_budget ?? ''}
                  onChange={(e) => update({ total_budget: e.target.value ? Number(e.target.value) : null })} /></label>
                <label className="text-sm">Minimum warranty (months)<input type="number" min={0} className={field} value={req.min_warranty_months ?? ''}
                  onChange={(e) => update({ min_warranty_months: e.target.value ? Number(e.target.value) : null })} /></label>
                <label className="text-sm">Delivery deadline<input type="date" className={field} value={req.delivery_deadline ?? ''}
                  onChange={(e) => update({ delivery_deadline: e.target.value || null })} /></label>
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-sm font-medium text-slate-700">Technical requirements</span>
                  <Button variant="ghost" onClick={() => update({ requirements: [...req.requirements, { attribute: 'power', operator: '>=', value: 0, unit: 'W', mandatory: true }] })}>
                    <Plus className="size-4" /> Add
                  </Button>
                </div>
                {req.requirements.length === 0 ? <p className="text-sm text-slate-400">None. Every product will pass compliance trivially.</p> : (
                  <div className="space-y-2">
                    {req.requirements.map((r, i) => (
                      <div key={i} className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2">
                        <select className={`${field} min-w-40 flex-1 !w-auto`} value={r.attribute} onChange={(e) => updateReq(i, { attribute: e.target.value })}>
                          {[...new Set([r.attribute, ...ATTRIBUTES])].map((a) => <option key={a} value={a}>{label(a)}</option>)}
                        </select>
                        <select className={`${field} !w-20`} value={r.operator} onChange={(e) => updateReq(i, { operator: e.target.value as Operator })}>
                          {OPERATORS.map((o) => <option key={o}>{o}</option>)}
                        </select>
                        <input aria-label="value" className={`${field} !w-24`} value={String(r.value)}
                          onChange={(e) => updateReq(i, { value: e.target.value === '' || isNaN(Number(e.target.value)) ? e.target.value : Number(e.target.value) })} />
                        <input aria-label="unit" className={`${field} !w-20`} placeholder="unit" value={r.unit ?? ''} onChange={(e) => updateReq(i, { unit: e.target.value || null })} />
                        <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={r.mandatory} onChange={(e) => updateReq(i, { mandatory: e.target.checked })} /> mandatory</label>
                        <button aria-label="remove requirement" className="ml-auto p-1 text-slate-400 hover:text-rose-600"
                          onClick={() => update({ requirements: req.requirements.filter((_, j) => j !== i) })}><Trash2 className="size-4" /></button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <span className="text-sm font-medium text-slate-700">Priorities (first = most important)</span>
                <div className="mt-2 flex flex-wrap gap-2">
                  {PRIORITIES.map((p) => {
                    const idx = req.priorities.indexOf(p)
                    return (
                      <button key={p} onClick={() => update({ priorities: idx >= 0 ? req.priorities.filter((x) => x !== p) : [...req.priorities, p].slice(0, 3) })}
                        className={`rounded-full px-3 py-1 text-xs ring-1 ring-inset ${idx >= 0 ? 'bg-accent-600 text-white ring-accent-600' : 'text-slate-600 ring-slate-300 hover:bg-slate-50'}`}>
                        {idx >= 0 && `${idx + 1}. `}{label(p)}
                      </button>
                    )
                  })}
                </div>
              </div>

              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={budgetHard} onChange={(e) => setBudgetHard(e.target.checked)} />
                Treat the budget as a hard limit (over-budget options are rejected, not just penalised)
              </label>

              {runAction.error && <ErrorBox message={runAction.error} />}
              <div className="flex items-center justify-end gap-3 border-t border-slate-100 pt-4">
                <span className="text-xs text-slate-500">Runs discovery, verification, compliance, cost comparison, vendor & delivery checks and the recommendation.</span>
                <Button onClick={submit} busy={runAction.busy} disabled={!req.product_name || req.quantity < 1 || req.priorities.length === 0}>
                  Save & analyse
                </Button>
              </div>
            </div>
          )}
        </Card>
      </div>
    </>
  )
}
