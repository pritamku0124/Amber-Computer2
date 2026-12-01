# Models, costs, performance and hosting

Each figure is labelled **measured** (by `scripts/run_evaluation.py` or the memory check described below)
or **estimate** (not measurable without a paid API key). The two are never mixed.

## 1. Which models do what

| Task | How it is done | Model |
|---|---|---|
| Calculations: cost, GST, budget, slack, scores | Deterministic Python (`Decimal` money) | none |
| Pass/fail compliance, conflict detection, GSTIN check | Deterministic Python rules | none |
| Spec extraction from web pages, PDFs, Excel | Rule-based extractor with unit normalisation | none |
| Recommendation explanation | Generated from the computed numbers (template) | none |
| Free-text request parsing | Rules first; **optional** LLM fills only missing fields, and any number it returns must appear in the text | Claude **`claude-opus-5-5`** via the official `anthropic` SDK, JSON-schema structured output, `effort: low`, server-side refusal fallback (`fallbacks: "default"`) |

**Default configuration (`LLM_PROVIDER=none`) uses no AI model at all, so the AI cost is ₹0.** Every result in
`docs/EVALUATION.md` was produced in this mode. OpenAI and Gemini are accepted values for `LLM_PROVIDER`
but have no adapter yet, so they fall back to rules only.

Why so little AI? The brief asks for deterministic calculations and mandatory checks, and for evidence behind every
claim. Rules are free, instant, repeatable and auditable. The AI is kept to interpretation, where it adds value.

## 2. Cost per run

| Item | Cost | Basis |
|---|---|---|
| Full analysis (discovery + 6 agents), rules-only | **₹0 marginal** (compute only) | measured: no paid calls |
| Optional LLM request-parsing call (Claude Opus 5.5 at $4 / $20 per million input/output tokens) | **≈ $0.01–0.03 per call** | **estimate**: about 1,500 input tokens (guard prompt + schema + request text) and 300–900 output tokens including low-effort thinking. Only called when the rules miss a field. Not measured, because no API key is configured. |
| Web search (optional Tavily/Brave) | provider pricing | not used in the evaluation |

To measure real LLM costs: set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY`, then read `usage` on the API responses.

## 3. Response times (measured)

From `docs/EVALUATION.md` (Windows 11 laptop, Python 3.14, single user):

| What | Time |
|---|---|
| Full pipeline in-process (sample catalogue) | p50 ≈ 5 ms, p95 ≈ 9 ms |
| Full HTTP request: parse + save + discovery + 6 agents + all DB writes (in-memory SQLite, 30 runs) | ≈ 86 ms average |
| Reading 6 generated documents (PDF + Excel) | ≈ 160 ms |
| One real product web page (polite fetch + extraction) | 0.5–2 s, dominated by the network and the 2 s per-site politeness delay |
| MCP server start-up (stdio subprocess) / typical tool call | see EVALUATION.md §D |

## 4. Hardware & hosting

**Measured:** the backend process uses ~113 MB after start-up and peaked at **~130 MB** over 30 full HTTP runs.
The MCP server is a second process of similar size.

**Recommended** (derived from those measurements, **not load-tested**):

| Deployment | Suggested |
|---|---|
| Demo / pilot (a few users) | 1 vCPU, 1–2 GB RAM VM running `docker compose up` (Postgres + API + web + optional MCP) |
| Team use | 2 vCPU, 4 GB RAM; managed PostgreSQL; run the API with several workers *and* move rate limiting to Redis (counters are per process today) |
| Storage | uploads go to a Docker volume. Size depends on documents (15 MB limit each) |

## 5. Data source limitations

* No web-search key is configured, so discovery uses the synthetic sample catalogue, GeM exports, uploaded
  documents and **product pages the user supplies**. With a Tavily/Brave key, search results become leads to fetch.
* GeM has no open product API and scraping is not permitted. Only exported listings are read.
* Many real shop pages show "price on request". Those become no price, never a guessed one.
* Some real manufacturer pages state no model number. The system refuses to create a product from them unless the
  user gives a model hint (see EVALUATION.md, Crompton HDEF).
* GST registration status, financial health, licences and legal records are not checked (no data source).
