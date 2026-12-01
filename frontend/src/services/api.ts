// Thin, typed client for the FastAPI backend. Every call goes through `request()`, which adds
// the API key header and turns HTTP errors into ApiError with a readable message.
import type {
  AgentEnvelope,
  AgentRunDetail,
  AgentRunItem,
  Dashboard,
  McpStatus,
  ParsedRequest,
  ProcurementRequest,
  ProductDetail,
  RequestListItem,
  Review,
  Workspace,
} from '../types/api'

const BASE = '/api/v1'
const API_KEY = import.meta.env.VITE_API_KEY ?? ''

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function readableDetail(body: unknown): string {
  if (!body || typeof body !== 'object' || !('detail' in body)) return 'request failed'
  const detail = (body as { detail: unknown }).detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc: [...], msg: "..."}]
    return detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`).join('; ')
  }
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: unknown }).message)
  return JSON.stringify(detail)
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('X-API-Key', API_KEY)
  if (init.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the backend. Is the API server running on port 8000?')
  }
  const body = response.headers.get('content-type')?.includes('json') ? await response.json() : null
  if (!response.ok) throw new ApiError(response.status, readableDetail(body))
  return body as T
}

const post = <T>(path: string, data?: unknown) =>
  request<T>(path, { method: 'POST', body: data === undefined ? undefined : JSON.stringify(data) })

export const api = {
  dashboard: () => request<Dashboard>('/dashboard'),
  listRequests: () => request<RequestListItem[]>('/requests'),
  parseRequest: (text: string) => post<ParsedRequest>('/requests/parse', { text }),
  createRequest: (req: ProcurementRequest) => post<ProcurementRequest>('/requests', req),
  workspace: (id: string) => request<Workspace>(`/requests/${id}/workspace`),
  runPipeline: (id: string, body: { manufacturer_urls?: string[]; supplier_urls?: string[]; budget_is_hard_limit?: boolean } = {}) =>
    post<{ discovery: AgentEnvelope<unknown>; analysis: unknown }>(`/requests/${id}/run`, body),
  recommend: (id: string, budget_is_hard_limit: boolean) =>
    post<unknown>(`/requests/${id}/recommend`, { budget_is_hard_limit }),
  uploadDocument: (form: FormData) =>
    request<{ document: { id: string; filename: string; duplicate_upload: boolean }; warnings: string[]; saved: Record<string, number> }>(
      '/documents',
      { method: 'POST', body: form },
    ),
  product: (id: string) => request<ProductDetail>(`/products/${id}`),
  reviews: (status = 'open', requestId?: string) =>
    request<Review[]>(`/reviews?status=${status}${requestId ? `&request_id=${requestId}` : ''}`),
  decideReview: (id: string, decision: 'approved' | 'rejected' | 'resolved', reviewer: string, note: string, confirmedValue?: string) =>
    post<Review>(`/reviews/${id}/decision`, { decision, reviewer, note, confirmed_value: confirmedValue ?? null }),
  agentRuns: (params: { agent?: string; status?: string; request_id?: string } = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][])
    return request<AgentRunItem[]>(`/agent-runs?${q}`)
  },
  agentRun: (id: string) => request<AgentRunDetail>(`/agent-runs/${id}`),
  mcpStatus: () => request<McpStatus>('/mcp/status'),
}
