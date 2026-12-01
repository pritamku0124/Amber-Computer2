# Architecture — AI-Powered Procurement Intelligence System

> Living document. Updated at the end of every phase.

## 1. The big idea in one paragraph

A procurement manager (or Amber, through MCP) describes what they want to buy.
A **Procurement Orchestrator** turns that into a validated `ProcurementRequest`,
then hands it through a pipeline of **specialist agents**. Each agent does one job,
takes a structured (Pydantic) input, returns a structured output, and attaches
**evidence** (where each fact came from) and a **confidence** score.
Anything uncertain or contradictory becomes a **HumanReviewRequest** instead of
being silently guessed. The same result is served to the **React frontend** and to
**Amber via the MCP server**.

## 2. Key design rules

| Rule | Why |
|---|---|
| Deterministic Python for maths and mandatory checks | Prices, totals and pass/fail compliance must be reproducible and auditable. An LLM must never "decide" that 75 W ≥ 90 W. |
| LLM only for interpretation (reading messy documents, parsing free text, writing explanations) | That is where models add value; and it's optional — the system works with `LLM_PROVIDER=none`. |
| Every value carries its own `SourceEvidence` | So we can show *where* a number came from and detect when two sources disagree. |
| Conflicts are flagged, never auto-resolved | Brief requirement: FAN-500 at 75 W (supplier) vs 90 W (datasheet) must be surfaced. |
| Missing ≠ zero | A missing delivery charge is "unknown", which lowers confidence — not ₹0. |
| Price history is append-only | We store each price observation with its collection date. |
| Websites & uploads are untrusted data | Text from them is never treated as instructions (prompt-injection defence). |
| No purchasing | The system recommends; humans buy. |

## 3. Layers

```
User / Amber
   │
   ├── Frontend (React + TS + Vite + Tailwind)          frontend/
   │        │ HTTP/JSON
   ▼        ▼
FastAPI backend (validation, auth, uploads, DB)         backend/app/
   │
   ▼
Procurement Orchestrator (workflow + state + retries)   agents/orchestrator/
   │
   ├─ Product Discovery Agent ──── uses ── Data source connectors   data_sources/
   ├─ Document Analysis Engine ─────────── PDF / Excel / OCR        document_processing/
   ├─ Product Verification Agent ── uses ── Verification services   verification/
   ├─ Specification Compliance Agent
   ├─ Price & Bid Comparison Agent
   ├─ Vendor Verification Agent
   ├─ Delivery Risk Agent
   └─ Product Recommendation Agent
   │
   ▼
Structured JSON result ──► Frontend
                       └─► MCP server (official Python SDK) ──► Amber   mcp_server/
```

All agents import their input/output types from **`agents/shared/`** (the shared
schemas). That is what lets one agent's output feed straight into the next.

## 4. Folder responsibilities

| Folder | Responsibility |
|---|---|
| `backend/app/api` | FastAPI route handlers (thin — they call services). |
| `backend/app/core` | Settings (`config.py`), security, logging. |
| `backend/app/models` | SQLAlchemy ORM table classes. |
| `backend/app/database` | Engine/session setup. |
| `backend/app/services` | Glue between API, orchestrator and database. |
| `backend/app/middleware` | Rate limiting (`rate_limit.py`). |
| `agents/shared` | **Shared Pydantic schemas** + common agent base class (confidence, evidence, errors). |
| `agents/<name>` | One specialist agent each, independently callable. |
| `data_sources/*` | Source adapters (manufacturer, GeM, supplier, web search, quotations). Common interface so new providers plug in. |
| `document_processing/*` | Turn PDFs / Excel / scans into text + tables with page/sheet/row references. |
| `verification/*` | Pure-Python services: model-number matching, unit normalisation, source reliability, conflict detection. |
| `mcp_server` | MCP server exposing the 8 tools to Amber. Calls the same orchestrator/agents as the backend. |
| `database/` | Alembic migrations (`database/migrations/`). |
| `tests/` | Unit and API-level integration tests per area, MCP tests (real clients), `evaluation/` (datasets + regression guard). |
| `sample_data/` | Clearly labelled synthetic + real-public sample data. |

## 5. Database choice

* **Local dev:** SQLite file (`procurement.db`) — zero install.
* **Docker / production:** PostgreSQL 16 + pgvector via `docker-compose.yml`.
* Same SQLAlchemy models for both; only `DATABASE_URL` changes.
  SQLite-incompatible features (pgvector) are switched on only when running on Postgres.

## 6. AI providers

`LLM_PROVIDER` in `.env` selects `none | openai | gemini | anthropic`.
A single `LLMClient` interface hides the differences. With `none`, extraction uses
regex/table rules and explanations are template-generated from the deterministic
scoring — so tests and demos run offline and free.

## 7. Development phases

| # | Phase | Status |
|---|---|---|
| 1 | Project inspection & architecture setup | ✅ done |
| 2 | Database & shared schemas | ✅ done (39 tests) |
| 3 | Data source connectors | ✅ done (94 tests total) |
| 4 | Product Discovery Agent | ✅ done (126 tests total) |
| 5 | Document processing & Product Verification | ✅ done (171 tests total) |
| 6 | Specification Compliance Agent | ✅ done (184 tests total) |
| 7 | Price & Bid Comparison Agent | ✅ done (204 tests total) |
| 8 | Product Recommendation Agent + Orchestrator | ✅ done (217 tests total) |
| 9 | MCP server | ✅ done: 8 tools |
| 10 | Vendor & Delivery Risk agents | ✅ done (253 tests total) |
| 11 | Frontend integration | ✅ done: 10 screens, checked in a browser (262 Python tests) |
| 12 | Evaluation, security, Docker, review feedback, documentation | ✅ done (282 tests) |

## 8. Shared schemas (`agents/shared/schemas/`)

| File | Contents |
|---|---|
| `common.py` | `new_id`, model/name normalisers, enums (`SourceType`, `ComplianceStatus`, `Priority`, `ReviewReason`, `Severity`), `Confidence` (0–1), **`SourceEvidence`** |
| `procurement.py` | `Requirement` (attribute, operator, value, mandatory, weight), `ProcurementRequest` |
| `product.py` | `ProductSpecification` (one value + one evidence), `ManufacturerRecord`, `SupplierRecord`, `ProductRecord`, `SupplierQuotation` |
| `results.py` | `VerificationResult`, `SpecConflict`, `ComplianceResult`, `RequirementFinding`, `CostBreakdown`, `ComparisonResult`, `VendorAssessment`, `DeliveryRiskAssessment`, `RankedProduct`, `RecommendationResult`, `HumanReviewRequest` |
| `execution.py` | `AgentExecutionResult[T]`: the envelope every agent returns |

Rules the schemas enforce:
* Unknown fields are rejected (`extra="forbid"`), so typos are caught.
* Evidence must point to a URL or uploaded document (except user input and sample data, which is always flagged synthetic).
* A compliant or non-compliant finding must cite evidence. Without evidence the status can only be `unknown`.
* A `SpecConflict` holds at least 2 values, each with its own evidence.
* Any review reason forces `needs_human_review=True`, and a `provisional` recommendation always needs review.
* Missing charges are `None` (unknown), never 0.
* JSON round-trips are lossless, so one agent's output is the next agent's input.

## 9. Database (`backend/app/models/`, migrations in `database/migrations/`)

19 tables. Catalogue data (manufacturers, suppliers, products, specs, evidence, quotations)
is fully relational. Agent results store key columns for filtering plus the full Pydantic
result as JSON in `result`.

```
manufacturers 1─* products 1─* product_specifications *─1 source_evidence *─1 uploaded_documents
                     │  1─* product_sources ─────────────────┘
                     └─ 1─* supplier_quotations *─1 suppliers
procurement_requests 1─* compliance_results / comparisons / recommendations /
                         delivery_risk_assessments / agent_runs / human_reviews
```

* **Identity:** `UNIQUE(manufacturer_id, normalized_model, variant)` on products.
* **Append-only prices:** a SQLAlchemy `before_update` listener raises `PriceHistoryError`
  if code edits a stored quotation. A new price means a new row with its own `observed_at`.
* **SQLite foreign keys** are switched on per connection (`PRAGMA foreign_keys=ON`).
* **Migrations:** `python -m alembic upgrade head`. Constraint names follow a naming
  convention so the same migration runs on SQLite and Postgres.

## 10. Data sources (`data_sources/`)

Every source is an **adapter** with the same method, `search(SourceQuery) -> SourceResult`
(products + suppliers + quotations + leads + warnings + errors). The base class times
each call and turns any exception into a structured `AgentError`, so one broken source
never breaks discovery. `SourceRegistry.search_all` runs all available adapters in parallel.

| Adapter | Source | Input | Notes |
|---|---|---|---|
| `ManufacturerWebsiteAdapter` | Official product pages | URLs supplied by the user or by web-search leads | No crawling |
| `SupplierWebsiteAdapter` | Dealer pages | URLs | Also produces a `SupplierQuotation` from the listed price |
| `GeMExportAdapter` | GeM listings | CSV/XLSX exports in `GEM_EXPORT_DIR` | GeM has no open API, so we don't scrape it |
| `parse_quotation` | Supplier quotations | CSV/XLSX | Finds the header row below the letterhead and keeps sheet + row as evidence |
| `TavilySearchAdapter` / `BraveSearchAdapter` | Search APIs | API key | Return **leads** (URLs), not facts |
| `SampleCatalogAdapter` | `sample_data/catalog.json` | — | Synthetic, `.invalid` URLs, always flagged |

Shared helpers:
* `http.SafeFetcher`: http/https only, SSRF guard (blocks private/loopback/metadata IPs,
  re-checked on every redirect), robots.txt (5xx means disallowed), 401/403 are never bypassed,
  size and content-type limits, per-host delay, generic User-Agent.
* `html_text.html_to_text`: table rows become `Header: Value`; scripts and **hidden elements are dropped**.
* `safety.find_injection_attempts`: flags instruction-like text in sources as a warning. It is never obeyed.
* `document_processing/extraction/spec_extractor.py`: rule-based extraction plus unit normalisation
  (kW→W, inch/cm→mm, m³/h & CFM→CMM, years→months, g→kg, ₹ amounts).
* `parsing.py`: `"Extra"`/blank means `None` (unknown). Only `"Free"`/`"Included"`/`"Nil"` mean 0.

## 11. Agents: common skeleton (`agents/shared/base_agent.py`)

Every agent subclasses `BaseAgent[Input, Output]` and implements only `execute(data, ctx)`.
`run()` adds the rest: input validation (bad input → `failed` / `INVALID_INPUT`), timing,
exception capture (`INTERNAL_ERROR`, never a crash), status (`success` / `partial` / `failed`),
warnings, errors, human-review requests, and an optional `run_logger` that writes `agent_runs`
and `human_reviews`. A logging failure becomes a warning and never breaks the result.

## 12. Request understanding (`agents/product_discovery/request_parser.py`)

Free text → `ProcurementRequest`:
1. **Rules first:** quantity + product, budget per unit / total (₹, lakh, crore), star rating,
   warranty, numeric constraints ("at least 80 W", "max 0.075 kW"), deadline ("by 15 Jan 2027",
   "within 30 days"), delivery location, priorities ("cheapest" → `lowest_price`).
2. **Optional LLM** (`agents/shared/llm.py`, Claude via the official `anthropic` SDK,
   `claude-opus-5-5`, JSON-schema structured output, low effort, server-side refusal fallback)
   only fills fields the rules missed.
3. **Hallucination guard:** any number the LLM returns must literally appear in the text, or it is dropped.
4. Missing product or quantity → no request; the user is asked. Nothing is guessed.

## 13. Product Discovery Agent (`agents/product_discovery/`)

`DiscoveryInput` → `DiscoveryResult` (`agents/shared/schemas/discovery.py`)
1. Builds a `SourceQuery` and runs every available adapter in parallel.
2. **Merges** (`merge.py`): same product = exact normalised model + matching manufacturer
   (`verification/identity_matching/matcher.py`: "Ventrix" ~ "Ventrix Demo Industries (sample)").
   **All** spec values are kept with their evidence; conflicts are left for verification.
   Suppliers merge by GSTIN or company name, and quotation ids are re-pointed.
3. **Identity confidence** = noisy-OR of the best reliability per *distinct source type*,
   capped at 0.8 with no official manufacturer source. Below 0.6 → human review (`unknown_model`).
4. Status: one source failing → `partial`; all failing → `failed`; nothing found → `partial` + review.
5. Run confidence = mean identity confidence × share of sources that worked.

## 14. API (`backend/app/api/`)

All `/api/v1` routes need `X-API-Key` (constant-time compare). `/health` is public.

| Method | Path | Does |
|---|---|---|
| POST | `/api/v1/requests/parse` | free text → `ParsedRequest` (not saved) |
| POST | `/api/v1/requests` | save a `ProcurementRequest` |
| GET | `/api/v1/requests/{id}` | read it back |
| POST | `/api/v1/requests/{id}/discover` | run discovery, save products/specs/evidence/prices, log the run |
| GET | `/api/v1/sources` | which data sources are available |
| POST | `/api/v1/documents` | upload a datasheet / certificate / quotation / GeM export (multipart), extract and store, optionally attach to a request |
| POST | `/api/v1/requests/{id}/compliance` | check every candidate against the requirements; store results + reviews |
| POST | `/api/v1/requests/{id}/compare` | total cost of every current quote, ranked; excludes compliance-rejected products by default |
| POST | `/api/v1/requests/{id}/recommend` | orchestrated verify → compliance → compare → recommend on stored candidates |
| POST | `/api/v1/requests/{id}/run` | the whole workflow in one call (discover + analyse) |
| POST | `/api/v1/requests/{id}/vendors` | due-diligence checks for every supplier that quoted |
| POST | `/api/v1/requests/{id}/delivery` | delivery risk per current quote (optional `order_date`, `updates`) |
| POST | `/api/v1/requests/{id}/verify` | verify all candidate products of a request and store results + review requests |

Persistence (`backend/app/services/catalog_repository.py`) **upserts** manufacturers, suppliers
and products by identity, adds only new spec values and evidence, and **appends** price
observations (an identical observation is never stored twice).

## 15. Document processing (`document_processing/`, `backend/app/services/uploads.py`)

**Upload gate:** size limit checked while reading; extension allow-list (`.pdf .xlsx .csv`);
**content check** (a `.pdf` must start with `%PDF-`, an `.xlsx` must be a real Excel zip);
macro workbooks rejected; zip-bomb guard; CSV must be UTF-8 text. Files are stored as
`<sha256>.<ext>` (never the user's filename), and identical files are stored once.

**Reading:** `pdf/reader.py` reads page by page (pypdf; PyMuPDF when allowed). Pages without a
text layer are reported as "OCR needed" (`ocr/ocr.py`; Tesseract is not installed).
`extraction/document_extractor.py`:
* datasheet / certificate PDF → `ProductRecord`, **every spec cites its page**
* single-item PDF quotation (label: value layout) → product + `SupplierQuotation`
* Excel/CSV quotation → sheet + row evidence; GeM export → all rows imported
* a model-number hint that disagrees with the document is reported, never overridden
* instruction-like text in documents is flagged and ignored

## 16. Product Verification (`verification/`, `agents/product_verification/agent.py`)

| Service | Checks |
|---|---|
| `identity_matching/matcher.py` | same company/product, **variants** (FAN-450 vs FAN-450E), **domain matches manufacturer** |
| `conflict_detection/detector.py` | groups each attribute's values within a per-attribute tolerance; >1 group = conflict. Severity: **critical** if the disagreement changes a requirement outcome, high if ≥10% apart or mandatory, medium otherwise, low for text |
| `specification_validation/requirements.py` | `values_agree()`, `evaluate(requirement, value)`, shared with the compliance phase |
| `source_validation/prices.py` | stale (> `PRICE_STALE_AFTER_DAYS`) and expired quotes; price outliers (×1.5 from the median) |
| `source_validation/reliability.py` | identity confidence (noisy-OR over source types) |

The agent produces a `VerificationResult` per product: `model_match` (exact/variant/unknown),
`manufacturer_verified` (True/False/None = not checkable), `identity_verified`, `conflicts`
(each value with its own evidence), `missing_fields` (from the request's mandatory requirements, plus
"price"), `stale_quotation_ids`, `duplicate_of`, notes, confidence and review reasons. Every
problem also becomes a `HumanReviewRequest` stored in `human_reviews`.

Confidence starts at identity confidence and is multiplied down: conflicts (critical ×0.5,
high ×0.7, medium ×0.85, low ×0.95), each missing mandatory attribute ×0.75, stale prices ×0.9,
foreign "official" domain ×0.6. Below 0.5 → `low_confidence` review.

**Migration 2** (`25bfe5c23dd4`) added `procurement_requests.candidate_product_ids`: the products
found for a request by discovery or uploads, which `/verify` checks.

## 17. Specification Compliance Agent (`agents/compliance/agent.py`)

`ComplianceInput` (request + products + quotations) → `ComplianceReport`
(`eligible_product_ids` / `needs_review_product_ids` / `rejected_product_ids` + one `ComplianceResult` per product).

Requirements checked = the request's requirements + `warranty_months >= min_warranty_months` (added once).
For each requirement, every value from every source is evaluated with the same
`evaluate()` used by verification (units must match; canonical units come from extraction):

| Values found | Finding | Review |
|---|---|---|
| all pass | `compliant`, cites every agreeing source | `low_confidence` if the best source < 0.7 reliability |
| all fail | `non_compliant`, cites every failing source | (same) |
| some pass, some fail | `unknown`, "sources disagree" | `conflicting_specifications` |
| none / not comparable | `unknown` | `missing_mandatory_info` |

Product verdict: any mandatory `non_compliant` → **rejected** (`mandatory_passed=False`); else any mandatory
`unknown` → **needs review** (`None`); else **eligible** (`True`). Once a product is clearly rejected, its other
unknowns no longer raise reviews (they can't change the outcome). Supplier-quoted warranties count as evidence.
Confidence = mean over mandatory findings of the best agreeing source's reliability (unknown = 0.3).

## 18. Price & Bid Comparison Agent (`agents/bid_comparison/`)

**Cost engine** (`costing.py`, pure function, `Decimal` money rounded half-up to the paisa):

```
gross = unit price × quantity
base  = gross              (or gross / (1+GST) if the price INCLUDES GST and the rate is known)
discount = base × discount%            no discount stated → 0, recorded as an assumption
tax   = (base − discount) × GST%       rate unknown → MISSING (unless price is GST-inclusive)
total = base − discount + tax + delivery + other     delivery unknown → MISSING, never 0
```

* GST stated but inclusion unclear → assumed **extra** (higher, safer) and recorded in `assumptions`.
* `missing_components` makes a breakdown incomplete; `total_known_cost` is then "known so far".
* `budget_check`: over budget even with unknowns → `False`; under but incomplete → `None` (can't confirm).
* MOQ above the needed quantity, or a short supply, is noted on the row.

**Agent** (`agent.py`): keeps the **latest observation per (product, supplier)** (older ones are history);
marks other-currency quotes not comparable (no invented exchange rates); computes every breakdown;
ranks comparable quotes by *complete → fresh → unit cost*; returns `best_quote_per_product`; warns
when an incomplete quote merely *looks* cheaper; raises a review if the top-ranked quote is
incomplete or stale. Confidence per row: complete 1.0 / incomplete 0.6, ×0.8 if stale.

The ranking is on price only. Phase 8 combines it with compliance, warranty, delivery and supplier reliability.

## 19. Product Recommendation Agent (`agents/recommendation/`)

**1. Hard filters.** These are never traded off against price:
a mandatory requirement fails · no comparable price · over budget (`budget_is_hard_limit=True`, the default;
with `False`, over-budget options stay in with a ×0.8 score penalty).

**2. Scoring** (`scoring.py`). Each criterion is scored 0–1 *relative to the other eligible options*:

| Criterion | Score |
|---|---|
| price | cheapest unit cost ÷ this unit cost |
| performance | headroom over numeric requirements using the **least favourable** source value (meets exactly = 0, +50% = 1); 0.5 for all if nothing is measurable |
| warranty | min(quoted, spec) months ÷ best |
| delivery | (fastest + 1) ÷ (days + 1); unknown = 0 |
| reliability | mean of verification confidence (or compliance confidence) and vendor reliability (Phase 10) |

`total = 100 × Σ weight × score`. Weights come from the request's priorities (first ×1, second ×0.5,
third ×0.25, normalised). See `WEIGHTS`; every weight used is returned in the result.

**3. Status.** `recommended` / `provisional` (the winner has any of: unconfirmed compliance, incomplete or
stale price, unconfirmed budget fit, high/critical source conflicts, unverified identity, an unverified
supplier, or delivery risk) / `no_eligible_product` (with "if the budget can be raised: …" hints).
A close call (< 3 points) lowers confidence and raises a review. The explanation is generated from the numbers and
explicitly names cheaper options that were rejected and why. Unknowns score 0 and are listed as disadvantages.

## 20. Procurement Orchestrator (`agents/orchestrator/orchestrator.py`)

`discover()` and `analyse()`: verification (optional) → compliance (**required**) → comparison over all
quotes (skipped if none) → vendor verification (optional) → delivery risk (optional) → recommendation (**required**). Each step gets a `StepSummary` (run id, status,
attempts, confidence, duration, error codes). A failure with a *retryable* error is retried once; a failed
required step stops the pipeline with `status="failed"`. All review requests are collected. The same
orchestrator will serve the MCP server.

## 21. MCP server (`mcp_server/`), see [MCP.md](MCP.md) for connection instructions

```
Amber ──MCP (stdio or Streamable HTTP + bearer)──► mcp_server/server.py   (official SDK v2 MCPServer, 6 tools)
                                                     │  typed args → JSON schema, ToolResult[...] → output schema
                                                     ▼
                                       mcp_server/service.py   ProcurementService (internal interface)
                                                     │  own DB session per call
                                                     ▼
                              ProcurementOrchestrator / agents / catalog_repository  (same code as the HTTP API)
```

* `schemas/outputs.py`: compact outputs (summaries + ids) in a common envelope: `ok, tool, data,
  confidence, needs_human_review, review_reasons, warnings, contains_synthetic_data, run_ids, note`.
* Anticipated failures → `ServiceError(code)` → MCP `ToolError` (`is_error=True`, JSON `{code, message}`).
  Unexpected exceptions are logged with a traceback, and the client sees a generic failure.
* Every call → `mcp_tool_logs`. HTTP transport: pure-ASGI `BearerAuth` middleware (constant-time
  compare); refuses to start without a 16+ character `MCP_API_KEY`.
* Paths (`.env`, SQLite file, uploads) resolve from the project root, so a client can launch the server
  from any folder (this is tested).

## 22. Vendor Verification Agent (`agents/vendor_verification/`, `verification/source_validation/gstin.py`)

| Check | How | Possible status |
|---|---|---|
| `gst` | GSTIN format, **official check-character algorithm**, state code vs stated location (cities mapped to states) | `partial` (well-formed; **active registration not checked**: GST portal not integrated) / `failed` / `unavailable` (no GSTIN) |
| `registration` | GeM seller evidence (supplier record or its GeM price listings) | `verified` / `unavailable` |
| `experience` | price history on file | `partial` (activity only) / `unavailable` |
| `licensing`, `financial`, `safety`, `legal_records` | no integrated source | always `unavailable`, with how to obtain |

Reliability = noisy-OR of identity signals (GST partial 0.7, GeM 0.85), capped at 0.9; an invalid GSTIN → 0.1;
nothing checkable → `None`. Review (`unverified_supplier`) only for an invalid GSTIN or no identity check
at all. "Optional checks unavailable" alone does not trigger review, because otherwise every supplier would be flagged.

## 23. Delivery Risk Agent (`agents/delivery_risk/agent.py`)

Expected = order date + **the supplier's own stated lead time** (or a later `DeliveryUpdate` with evidence);
slack = deadline − expected. Risk: high (slack < 0, reported delay, short supply) / medium (slack below
max(3 days, 20% of lead time), or a stale quote) / low / **unknown when no lead time is stated (never invented)**.
No deadline → low, with the reason stated.

**In the recommendation:** vendor reliability joins the reliability criterion; an unverified supplier, or high/unknown
delivery risk against a deadline, makes the option **provisional**; a high-risk quote gets half credit on delivery.
With the sample data the brief's example is therefore *provisional*: BL-EX300 is still the best choice, but
QuickAir has no GSTIN on record (sample scenario 6).

## 24. Frontend (`frontend/`): React 19 + TypeScript 7 (strict) + Vite 8 + Tailwind 4

```
src/
  main.tsx, App.tsx          routes (react-router)
  layouts/AppLayout.tsx      navy sidebar (top bar on phones), live API health indicator
  services/api.ts            typed fetch client: adds X-API-Key, turns HTTP errors into readable ApiError
  hooks/useApi.ts            useApi (load/loading/error/reload; ignores late responses) + useAction (button busy/error)
  types/api.ts               TypeScript mirrors of the backend JSON
  components/ui.tsx          Card, Badge, StatusPill, Button, Table, Meter, Stat, EmptyState, ErrorBox, SyntheticNotice
  components/Evidence.tsx    source chips (type, link/document, page/sheet/row, excerpt); sample .invalid URLs are not links
  pages/                     Dashboard, NewRequest, Requests, RequestWorkspace (+ workspace/ tabs), ProductDetails,
                             ReviewCenter, AgentLogs, McpStatus
```

| Brief screen | Route |
|---|---|
| Dashboard | `/` |
| New Procurement Request | `/new` (parse → review every field → save & analyse) |
| Product Discovery | `/requests/:id/discovery` (+ URLs, document upload) |
| Product Comparison | `/requests/:id/comparison` (expandable cost breakdown) |
| Product Details | `/products/:id` (every value with its own source; price history) |
| AI Recommendation | `/requests/:id/recommendation` (status banner, score bars, trade-offs, rejected, evidence) |
| Source & Verification Center | `/requests/:id/verification` (conflicts side by side, compliance, supplier checks, delivery risk) |
| Human Review Center | `/reviews` (decide with name + note; decisions are final) |
| Agent Execution Logs | `/logs` (filters, input/output of each run) |
| MCP Connection & Tool Status | `/mcp` (real tool list, usage, recent calls, client config) |

**Backend support** (`backend/app/api/views.py`): `GET /requests`, `GET /requests/{id}/workspace` (latest result
of every agent), `GET /products/{id}`, `GET /reviews`, `POST /reviews/{id}/decision`, `GET /agent-runs[/{id}]`,
`GET /mcp/status`, `GET /dashboard`. CORS allows only the configured frontend origins.
In development the Vite server proxies `/api` to FastAPI (`BACKEND_URL`, default `http://127.0.0.1:8000`).
**Every number on screen comes from a stored record or agent run.** There are no decorative figures.

Re-running an analysis does not re-queue identical *open* review items (deduplicated by request + reason + description).

## 25. Phase 12 additions

* **Rate limiting** (`backend/app/middleware/rate_limit.py`): sliding one-minute window per client (hashed API key or IP);
  120/min general, 20/min for heavy endpoints; `429` + `Retry-After`; `/health` exempt. Tests reset counters per test.
* **Human decisions feed back** (`catalog_repository.apply_confirmed_values`, `supplier_attestations`): a reviewer can
  confirm which conflicting value is correct (`confirmed_value` on `POST /reviews/{id}/decision`, radio choice in the UI).
  Later analyses keep only agreeing values plus a `user_input` "Confirmed by …" evidence (reliability 0.9). The other
  values stay stored and are shown on the product page (`load_product(..., apply_reviews=False)`). Approving an
  *unverified supplier* adds reviewer attestation, which the vendor agent counts as registration evidence. It never
  overrides an invalid GSTIN.
* **Docker** (`docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile` + `nginx.conf`, `scripts/docker-entrypoint.sh`):
  PostgreSQL 16 (pgvector image), API, nginx-served web app, optional MCP-over-HTTP profile. Migrations run at
  container start. The migrations were rendered as **PostgreSQL SQL offline** (`alembic upgrade head --sql`) and produce
  all 19 tables. The containers themselves were **not run** (Docker is not installed on the dev machine).
* **Real web pages**: testing on real shop and manufacturer pages exposed and fixed four extraction problems:
  label/value on separate lines, "similar products" sections mixed into the product, "SKU" as model code, space-grouped
  rupee amounts. It also exposed one false value, a customer-review "1 star" read as an energy rating. Manufacturer and
  dealer pages that show a price now record it (GST-inclusive detection).
* **Evaluation** (`scripts/run_evaluation.py` → `docs/EVALUATION.md`, `docs/evaluation_results.json`): an unseen synthetic
  category, live real pages (dev vs test split), response times and MCP reliability. `tests/evaluation` guards the
  guarantees (0 unsupported values, 100% traceability, exact costs, never recommending a non-compliant product).
* Documents: `MODELS_AND_COSTS.md`, `SECURITY.md`, `DEMO.md`, `PITCH.md`.
* Sample brands renamed to coined "Demo" names, because one earlier fictional name belonged to a real fan maker.

## 26. Honest limitations (kept up to date)

* **Extraction recall** is 79% on the unseen synthetic set and 91% on real test pages. Known misses: "Input Voltage",
  "IP 65 rated" in running text, "Warranty Period (years): 5", unitless "Wattage: 350", "Blade Length … Millimetre".
  Precision was 100%, with no invented values.
* **Discovery needs inputs**: without a web-search key it uses supplied URLs, uploads, GeM exports and the sample
  catalogue. Manufacturer pages that name no brand or model need a hint (the system won't guess).
* GeM: exported listings only (no API, no scraping).
* Not checked (no data source): active GST registration, financial health, licences, legal records. OCR is not installed.
* LLM: only Claude is wired, and only for request parsing. Extraction and explanations are rule-based. OpenAI/Gemini have no adapter yet.
* Docker/PostgreSQL configuration is written and the SQL is validated, but the containers haven't been run.
  Money is stored as FLOAT (calculations use Decimal). NUMERIC would be better for storage.
* Equivalence of *different* models isn't assessed; matching is exact model + manufacturer.
* Security: one shared API key (visible in the frontend bundle), per-process rate-limit counters, a shared MCP
  bearer token, no user accounts. See `SECURITY.md`.
* Recommendation weights are reasoned defaults, not calibrated against expert decisions.
* No automated browser tests; the UI was checked manually in a browser. `oxlint` is intermittently blocked by
  Windows Smart App Control; strict `tsc` is the reliable frontend check.
* Delivery uses calendar days and stated lead times (no holidays or transit modelling). Order-level quotation lines
  without a product (e.g. installation) are skipped with a warning.
