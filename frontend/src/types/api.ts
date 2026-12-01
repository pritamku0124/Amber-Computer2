// TypeScript shapes of the backend's JSON. They mirror the Pydantic schemas
// (agents/shared/schemas) and the view endpoints (backend/app/api/views.py).

export type Priority = 'lowest_price' | 'best_performance' | 'longest_warranty' | 'fastest_delivery' | 'best_value'
export type Operator = '>=' | '<=' | '==' | '!=' | 'contains' | 'in'

export interface Requirement {
  attribute: string
  operator: Operator
  value: number | string | string[]
  unit?: string | null
  mandatory: boolean
  weight?: number
  description?: string | null
}

export interface ProcurementRequest {
  id: string
  product_name: string
  category?: string | null
  quantity: number
  currency: string
  budget_per_unit?: number | null
  total_budget?: number | null
  min_warranty_months?: number | null
  requirements: Requirement[]
  delivery_deadline?: string | null
  delivery_location?: string | null
  priorities: Priority[]
  raw_text?: string | null
  created_at?: string
}

export interface ParsedRequest {
  request: ProcurementRequest | null
  method: string
  missing_fields: string[]
  llm_fields: string[]
  notes: string[]
  confidence: number
}

export interface Evidence {
  id?: string
  source_type: string
  url?: string | null
  document_id?: string | null
  document_name?: string | null
  document?: string | null
  page?: number | null
  sheet?: string | null
  row?: number | null
  excerpt?: string | null
  retrieved_at?: string | null
  reliability?: number | null
  is_synthetic?: boolean
}

export interface Spec {
  name: string
  value_raw: string
  value_numeric: number | null
  unit: string | null
  evidence: Evidence
}

export interface RequestListItem {
  id: string
  product_name: string
  quantity: number
  status: string
  created_at: string
  budget_per_unit: number | null
  total_budget: number | null
  currency: string
  delivery_deadline: string | null
  candidate_count: number
  open_reviews: number
}

export interface Candidate {
  id: string
  manufacturer: string
  model_number: string
  product_name: string
  category: string | null
  identity_confidence: number
  source_types: string[]
  has_official_source: boolean
  spec_attributes: string[]
  quotation_count: number
  lowest_unit_price: number | null
  suppliers: string[]
  is_synthetic: boolean
}

export interface Conflict {
  attribute: string
  severity: 'low' | 'medium' | 'high' | 'critical'
  values: Spec[]
  note: string | null
}

export interface VerificationResult {
  id: string
  product_id: string
  model_match: string
  manufacturer_verified: boolean | null
  identity_verified: boolean
  conflicts: Conflict[]
  missing_fields: string[]
  stale_quotation_ids: string[]
  duplicate_of: string | null
  notes: string[]
  confidence: number
  needs_human_review: boolean
  review_reasons: string[]
}

export interface Finding {
  attribute: string
  requirement: string
  mandatory: boolean
  status: 'compliant' | 'non_compliant' | 'unknown'
  actual_value: string | null
  evidence: Evidence[]
  note: string | null
}

export interface ComplianceResult {
  id: string
  product_id: string
  findings: Finding[]
  mandatory_passed: boolean | null
  confidence: number
  review_reasons: string[]
}

export interface CostBreakdown {
  quantity: number
  currency: string
  base_price: number
  discount: number | null
  tax: number | null
  delivery_charge: number | null
  other_charges: number | null
  total_known_cost: number
  unit_cost: number
  missing_components: string[]
  assumptions: string[]
  is_complete: boolean
}

export interface ComparisonRow {
  product_id: string
  supplier_id: string
  quotation_id: string
  unit_price: number
  breakdown: CostBreakdown | null
  comparable: boolean
  rank: number | null
  within_budget: boolean | null
  price_is_stale: boolean
  delivery_days: number | null
  warranty_months: number | null
  notes: string[]
  evidence: Evidence[]
}

export interface ComparisonResult {
  id: string
  currency: string
  quantity: number
  rows: ComparisonRow[]
  ranking: string[]
  best_quote_per_product: Record<string, string>
  superseded_quotation_ids: string[]
  notes: string[]
  confidence: number
  created_at: string
}

export interface RankedProduct {
  rank: number
  product_id: string
  supplier_id: string | null
  quotation_id: string | null
  total_score: number
  score_breakdown: Record<string, number>
  total_cost: number | null
  unit_cost: number | null
  cost_is_complete: boolean | null
  advantages: string[]
  disadvantages: string[]
  manufacturer: string | null
  model_number: string | null
  product_name: string | null
  supplier_name: string | null
  compliance: 'eligible' | 'needs_review' | null
  warranty_months: number | null
  delivery_days: number | null
  provisional_reasons: string[]
}

export interface RejectedProduct {
  product_id: string
  label: string | null
  reasons: string[]
  unit_cost: number | null
}

export interface Recommendation {
  id: string
  status: 'recommended' | 'provisional' | 'no_eligible_product'
  priorities: Priority[]
  recommended: RankedProduct | null
  alternatives: RankedProduct[]
  rejected: RejectedProduct[]
  explanation: string
  evidence: Evidence[]
  weights: Record<string, number>
  notes: string[]
  contains_synthetic_data: boolean
  confidence: number
  needs_human_review: boolean
  review_reasons: string[]
  created_at: string
}

export interface VendorCheck {
  check: string
  status: 'verified' | 'partial' | 'failed' | 'unavailable'
  evidence: Evidence[]
  note: string | null
}

export interface VendorAssessment {
  supplier_id: string
  supplier_name: string | null
  checks: VendorCheck[]
  reliability_score: number | null
  summary: string
  confidence: number
  needs_human_review: boolean
}

export interface DeliveryRisk {
  product_id: string
  supplier_id: string
  quotation_id: string | null
  promised_delivery_days: number | null
  required_by: string | null
  expected_delivery_date: string | null
  slack_days: number | null
  risk_level: 'low' | 'medium' | 'high' | 'unknown'
  reasons: string[]
  evidence: Evidence[]
  confidence: number
}

export interface Review {
  id: string
  request_id: string | null
  entity_type: string
  entity_id: string
  reason: string
  severity: 'low' | 'medium' | 'high' | 'critical'
  description: string
  details: Record<string, unknown>
  status: 'open' | 'approved' | 'rejected' | 'resolved'
  resolution_note: string | null
  created_at: string
  resolved_at: string | null
}

export interface Workspace {
  request: ProcurementRequest
  status: string
  created_at: string
  candidates: Candidate[]
  suppliers: Record<string, string>
  verification: Record<string, VerificationResult>
  compliance: Record<string, ComplianceResult>
  comparison: ComparisonResult | null
  recommendation: Recommendation | null
  vendors: Record<string, VendorAssessment>
  delivery: DeliveryRisk[]
  open_reviews: Review[]
}

export interface SourcedSpec {
  attribute: string
  value: string
  numeric_value: number | null
  unit: string | null
  source: Evidence
}

export interface SourcedQuote {
  quotation_id: string
  supplier: string
  unit_price: number
  currency: string
  price_includes_tax: boolean | null
  tax_rate_percent: number | null
  delivery_charge: number | null
  delivery_days: number | null
  warranty_months: number | null
  observed_at: string
  valid_until: string | null
  source: Evidence
}

export interface ProductDetail {
  product_id: string
  manufacturer: string
  model_number: string
  product_name: string
  datasheet_url: string | null
  specifications: SourcedSpec[]
  product_sources: Evidence[]
  quotations: SourcedQuote[]
  is_synthetic: boolean
}

export interface AgentRunItem {
  id: string
  request_id: string | null
  agent_name: string
  status: 'success' | 'partial' | 'failed'
  confidence: number | null
  started_at: string
  duration_ms: number | null
  errors: { code: string; message: string; retryable: boolean }[]
}

export interface AgentRunDetail extends AgentRunItem {
  finished_at: string | null
  input: unknown
  output: unknown
}

export interface Dashboard {
  requests: { total: number; by_status: Record<string, number> }
  reviews: { open: number; open_by_severity: Record<string, number> }
  agent_runs_24h: { total: number; by_status: Record<string, number> }
  agent_performance: { agent: string; runs: number; avg_ms: number | null }[]
  recommendations: Record<string, number>
  mcp_calls: { total: number; by_status: Record<string, number> }
  catalog: { products: number; suppliers: number; price_observations: number; synthetic_products: number }
  sample_data_enabled: boolean
  recent_requests: RequestListItem[]
}

export interface McpStatus {
  server: { name: string; version: string; transports: string[]; http_token_configured: boolean }
  tools: {
    name: string
    title: string | null
    description: string | null
    read_only: boolean
    required_args: string[]
    usage: { calls: number; errors: number; avg_ms: number | null }
  }[]
  recent_calls: { id: string; tool: string; status: string; duration_ms: number | null; error: string | null; created_at: string }[]
  stdio_config: unknown
}

export interface AgentEnvelope<T> {
  run_id: string
  agent_name: string
  status: 'success' | 'partial' | 'failed'
  output: T | null
  confidence: number
  errors: { code: string; message: string }[]
  warnings: string[]
}
