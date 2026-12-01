// MCP Connection & Tool Status: the real tool list (read from the MCP server definition), usage
// statistics from mcp_tool_logs, recent calls, and a copy-ready client configuration.
import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { dateTime, ms } from '../components/format'
import { Badge, Button, Card, ErrorBox, PageHeader, Spinner, StatusPill, Table, Td } from '../components/ui'
import { useApi } from '../hooks/useApi'
import { api } from '../services/api'

export default function McpStatusPage() {
  const { data, error, loading, reload } = useApi(api.mcpStatus)
  const [copied, setCopied] = useState(false)
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox message={error} onRetry={reload} />
  if (!data) return null
  const config = JSON.stringify(data.stdio_config, null, 2)
  const copy = async () => {
    await navigator.clipboard.writeText(config)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  return (
    <>
      <PageHeader title="MCP connection & tools" subtitle="How Amber calls this system without the frontend."
        actions={<Button variant="secondary" onClick={reload}>Refresh</Button>} />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Server">
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between gap-4"><dt className="shrink-0 text-slate-500">Name</dt><dd className="break-all text-right font-mono">{data.server.name}</dd></div>
            <div className="flex justify-between gap-4"><dt className="shrink-0 text-slate-500">Version</dt><dd>{data.server.version}</dd></div>
            <div className="flex justify-between gap-4"><dt className="shrink-0 text-slate-500">Transports</dt><dd className="text-right">{data.server.transports.join(', ')}</dd></div>
            <div className="flex justify-between gap-4"><dt className="shrink-0 text-slate-500">HTTP bearer token</dt>
              <dd>{data.server.http_token_configured ? <Badge tone="good">configured</Badge> : <Badge tone="warn">not set (stdio only)</Badge>}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-slate-500">The MCP server is a separate process (<code>python -m mcp_server.server</code>). This page reads its tool definitions and the shared call log.</p>
        </Card>
        <Card title="Local client configuration (stdio)" className="lg:col-span-2"
          actions={<Button variant="ghost" onClick={copy}>{copied ? <Check className="size-4" /> : <Copy className="size-4" />} {copied ? 'Copied' : 'Copy'}</Button>}>
          <pre className="overflow-auto rounded-lg bg-slate-900 p-4 font-mono text-xs text-slate-100">{config}</pre>
          <p className="mt-2 text-xs text-slate-500">Standard MCP client format. Remote setup and the bearer token are described in docs/MCP.md.</p>
        </Card>
      </div>

      <Card title={`Tools (${data.tools.length})`} className="mt-6">
        <Table head={['Tool', 'Description', 'Required', 'Calls', 'Errors', 'Avg time']}>
          {data.tools.map((t) => (
            <tr key={t.name}>
              <Td><div className="font-mono text-sm font-medium">{t.name}</div>{t.read_only && <Badge tone="good">read-only</Badge>}</Td>
              <Td className="max-w-xl text-xs text-slate-600">{t.description}</Td>
              <Td className="font-mono text-xs">{t.required_args.join(', ') || '—'}</Td>
              <Td className="tabular">{t.usage.calls}</Td>
              <Td className="tabular">{t.usage.errors || '—'}</Td>
              <Td className="tabular">{ms(t.usage.avg_ms)}</Td>
            </tr>
          ))}
        </Table>
      </Card>

      <Card title="Recent tool calls" className="mt-6">
        {data.recent_calls.length === 0 ? <p className="text-sm text-slate-500">No MCP calls recorded yet. Connect a client and call a tool.</p> : (
          <Table head={['When', 'Tool', 'Status', 'Duration', 'Error']}>
            {data.recent_calls.map((c) => (
              <tr key={c.id}>
                <Td className="whitespace-nowrap text-xs text-slate-500">{dateTime(c.created_at)}</Td>
                <Td className="font-mono text-xs">{c.tool}</Td>
                <Td><StatusPill status={c.status} /></Td>
                <Td className="tabular">{ms(c.duration_ms)}</Td>
                <Td className="max-w-md text-xs text-rose-700">{c.error ?? ''}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  )
}
