// Agent Execution Logs: every agent run recorded by the orchestrator / API / MCP server.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { dateTime, label, ms } from '../components/format'
import { Button, Card, EmptyState, ErrorBox, Meter, PageHeader, Spinner, StatusPill, Table, Td } from '../components/ui'
import { useAction, useApi } from '../hooks/useApi'
import { api } from '../services/api'
import type { AgentRunDetail } from '../types/api'

const AGENTS = ['product_discovery', 'product_verification', 'specification_compliance', 'bid_comparison',
  'vendor_verification', 'delivery_risk', 'product_recommendation']

export default function AgentLogs() {
  const [agent, setAgent] = useState('')
  const [status, setStatus] = useState('')
  const { data, error, loading, reload } = useApi(() => api.agentRuns({ agent, status }), `${agent}|${status}`)
  const [detail, setDetail] = useState<AgentRunDetail | null>(null)
  const open = useAction()

  return (
    <>
      <PageHeader title="Agent execution logs" subtitle="One row per agent call, with duration, confidence and errors."
        actions={<>
          <select className="rounded-lg border border-slate-300 px-3 py-2 text-sm" value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="">all agents</option>{AGENTS.map((a) => <option key={a} value={a}>{label(a)}</option>)}
          </select>
          <select className="rounded-lg border border-slate-300 px-3 py-2 text-sm" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">any status</option>{['success', 'partial', 'failed'].map((s) => <option key={s}>{s}</option>)}
          </select>
          <Button variant="secondary" onClick={reload}>Refresh</Button>
        </>} />
      <div className="grid gap-6 xl:grid-cols-5">
        <Card className="xl:col-span-3">
          {loading && !data ? <Spinner /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data?.length ? <EmptyState title="No runs match" /> : (
            <Table head={['Agent', 'Status', 'Confidence', 'Duration', 'Request', 'Started', '']}>
              {data.map((r) => (
                <tr key={r.id} className={detail?.id === r.id ? 'bg-sky-50' : 'hover:bg-slate-50'}>
                  <Td className="font-medium">{label(r.agent_name)}</Td>
                  <Td><StatusPill status={r.status} />{r.errors.length > 0 && <div className="mt-1 text-xs text-rose-600">{r.errors.map((e) => e.code).join(', ')}</div>}</Td>
                  <Td><Meter value={r.confidence} /></Td>
                  <Td className="tabular">{ms(r.duration_ms)}</Td>
                  <Td>{r.request_id ? <Link to={`/requests/${r.request_id}`} className="font-mono text-xs text-accent-600 hover:underline">{r.request_id}</Link> : '—'}</Td>
                  <Td className="whitespace-nowrap text-xs text-slate-500">{dateTime(r.started_at)}</Td>
                  <Td><Button variant="ghost" onClick={async () => setDetail((await open.run(() => api.agentRun(r.id))) ?? null)}>Details</Button></Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title={detail ? `${label(detail.agent_name)} · ${detail.id}` : 'Run details'} className="xl:col-span-2">
          {open.error && <ErrorBox message={open.error} />}
          {!detail ? <p className="text-sm text-slate-500">Select a run to see its input, output and errors.</p> : (
            <div className="space-y-3 text-xs">
              {detail.errors.map((e, i) => <div key={i} className="rounded bg-rose-50 p-2 text-rose-800"><strong>{e.code}</strong>: {e.message}</div>)}
              <details open><summary className="cursor-pointer font-medium text-slate-700">Output</summary>
                <pre className="mt-2 max-h-96 overflow-auto rounded bg-slate-900 p-3 font-mono text-[11px] text-slate-100">{JSON.stringify(detail.output, null, 2)}</pre></details>
              <details><summary className="cursor-pointer font-medium text-slate-700">Input</summary>
                <pre className="mt-2 max-h-96 overflow-auto rounded bg-slate-900 p-3 font-mono text-[11px] text-slate-100">{JSON.stringify(detail.input, null, 2)}</pre></details>
            </div>
          )}
        </Card>
      </div>
    </>
  )
}
