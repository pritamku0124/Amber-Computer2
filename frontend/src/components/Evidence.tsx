// Shows WHERE a fact came from: source type, link or document, page/sheet/row, and the quoted excerpt.
import { ExternalLink, FileText, FlaskConical } from 'lucide-react'
import type { Evidence } from '../types/api'
import { sourceLabel } from './sources'
import { Badge } from './ui'

/** Only real http(s) addresses become links; the reserved .invalid domain (sample data) never resolves. */
function linkable(url: string | null | undefined): string | null {
  if (!url || !/^https?:\/\//.test(url)) return null
  try {
    return new URL(url).hostname.endsWith('.invalid') ? null : url
  } catch {
    return null
  }
}

function location(e: Evidence): string {
  return [e.page && `p.${e.page}`, e.sheet && `sheet ${e.sheet}`, e.row && `row ${e.row}`].filter(Boolean).join(', ')
}

/** URLs are shown as text; only http(s) links are clickable, and they open without a referrer. */
export function EvidenceChip({ e }: { e: Evidence }) {
  const doc = e.document_name ?? e.document ?? e.document_id
  const loc = location(e)
  const safeUrl = linkable(e.url)
  return (
    <div className="flex min-w-0 flex-col gap-0.5 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={e.source_type.startsWith('manufacturer') || e.source_type === 'certification' ? 'accent' : 'neutral'}>
          {sourceLabel(e.source_type)}
        </Badge>
        {e.is_synthetic && <span title="synthetic sample data"><FlaskConical className="size-3.5 text-violet-500" /></span>}
        {safeUrl ? (
          <a href={safeUrl} target="_blank" rel="noopener noreferrer" className="inline-flex min-w-0 items-center gap-1 text-accent-600 hover:underline">
            <span className="truncate">{new URL(safeUrl).hostname}</span> <ExternalLink className="size-3 shrink-0" />
          </a>
        ) : e.url ? (
          <span className="truncate text-slate-500" title={`${e.url} (sample address, not a real website)`}>{e.url.replace(/^https?:\/\//, '').split('/')[0]}</span>
        ) : doc ? (
          <span className="inline-flex min-w-0 items-center gap-1 text-slate-600"><FileText className="size-3 shrink-0" /><span className="truncate">{doc}</span></span>
        ) : null}
        {loc && <span className="text-slate-500">{loc}</span>}
      </div>
      {e.excerpt && <q className="truncate italic text-slate-500" title={e.excerpt}>{e.excerpt}</q>}
    </div>
  )
}

export function EvidenceList({ items, max = 4 }: { items: Evidence[]; max?: number }) {
  if (!items.length) return <span className="text-xs text-slate-400">no evidence</span>
  return (
    <div className="flex flex-col gap-2">
      {items.slice(0, max).map((e, i) => <EvidenceChip key={e.id ?? i} e={e} />)}
      {items.length > max && <span className="text-xs text-slate-400">+{items.length - max} more</span>}
    </div>
  )
}
