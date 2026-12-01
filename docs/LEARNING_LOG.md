# Learning Log

One entry per phase: what we built, concepts, problems & fixes, what to learn next.

---

## Phase 1 — Project inspection & architecture setup (2026-12-01)

### What we did
- Checked the machine: Python 3.14, Node 24, npm 11, Git present. **Docker and
  PostgreSQL not installed** → decided on SQLite for local dev, Postgres in Docker later.
- Created a new project folder and the modular folder skeleton.
- Wrote `.gitignore`, `.env.example`, `backend/requirements.txt`, `pytest.ini`.
- Wrote `docs/ARCHITECTURE.md`.
- Created a Python virtual environment and installed dependencies.
- Built a minimal FastAPI app with a `/health` endpoint and our first automated test.

### Key concepts
- **Separation of concerns** — each folder has one job. Agents don't know about HTTP;
  the API doesn't do maths; the MCP server doesn't duplicate logic.
- **Virtual environment (`.venv`)** — a private copy of Python packages for this project
  so it doesn't clash with other projects on your PC.
- **Environment variables / `.env`** — configuration and secrets live outside the code.
  `.env.example` is committed as a template; the real `.env` is git-ignored.
- **`__init__.py`** — marks a folder as a Python *package* so you can write
  `from agents.shared import schemas`.
- **pytest** — finds files named `test_*.py` and runs functions named `test_*`.
- **FastAPI `TestClient`** — calls your API in-process, no server needed.

### Problems & solutions
1. **`ImportError: DLL load failed ... An Application Control policy has blocked this file`**
   while importing SQLAlchemy.
   - *Meaning:* Windows **Smart App Control** refused to load a compiled extension
     (`_cache_key_cy...pyd`). Many Python packages ship fast C/Cython parts as `.pyd` files.
   - *How we inspected it:* imported each package one by one to see which ones fail,
     then looked inside `site-packages/sqlalchemy` and found `.py` fallbacks next to the `.pyd` files.
   - *Fix:* reinstall SQLAlchemy from source with `DISABLE_SQLALCHEMY_CEXT=1` and
     `--no-binary sqlalchemy`, so only the pure-Python version is installed.
   - *Why it works:* no `.pyd` file means nothing for Windows to block. It is a bit slower, which doesn't matter at our scale.
2. **`ModuleNotFoundError: No module named 'mupdf'`** from PyMuPDF.
   - *Misleading message:* the module exists. Loading the DLL directly with `ctypes`
     revealed the real error: Smart App Control blocked `_mupdf.pyd`.
   - *Fix:* PyMuPDF has no pure-Python mode, so we switched to **pypdf** (pure Python).
   - *Lesson:* when an error message seems wrong, reproduce the failing step on its own
     to get to the root cause.

### What to learn next
- Pydantic models & validation (Phase 2).
- SQL basics: tables, primary keys, foreign keys, indexes (Phase 2).

---

## Phase 2 — Database & shared schemas (2026-12-01)

### What we built
- `agents/shared/schemas/`: 15+ Pydantic models every agent will use.
- `backend/app/models/`: 19 SQLAlchemy tables. `backend/app/database/`: engine + sessions.
- An Alembic migration that creates the whole schema (`database/migrations/versions/`).
- 37 new tests (`tests/backend/test_schemas.py`, `tests/backend/test_database.py`). 39 in total, all passing.

### Key concepts
- **Pydantic model:** a class that *validates* data. `ProcurementRequest(quantity=0)` raises
  an error instead of letting bad data spread through the system.
- **Validators** (`@model_validator`): rules that involve several fields, e.g. "two budgets
  must agree" or "a compliant finding needs evidence".
- **Generics** (`AgentExecutionResult[ProductRecord]`): one envelope class, typed output.
- **ORM (SQLAlchemy):** Python classes ↔ database tables. `Mapped[str | None]` = nullable column.
- **Primary key / foreign key / unique constraint / index:** the ID, a link to another table,
  "no duplicates", and a lookup speed-up.
- **Migration (Alembic):** a versioned script that creates or changes tables, so every
  machine (SQLite now, Postgres later) gets the same schema.
- **Event listener:** code SQLAlchemy runs automatically, here to block price edits.
- **NULL vs 0:** "unknown delivery charge" ≠ "free delivery".
- **Test fixture** (`@pytest.fixture def db`): a fresh in-memory database for every test.

### Problems & solutions
1. **`computed_field` + `extra="forbid"` would break agent hand-off.** Computed values
   appear in the JSON output, and re-loading that JSON would reject them as unknown fields.
   *Fix:* made `normalized_model` / `normalized_name` normal fields that a validator always
   recomputes. A round-trip test guards this.
2. **`alembic.exe: Permission denied`.** Smart App Control blocks the small launcher `.exe`
   files pip creates. *Fix:* run `python -m alembic ...`. It is the same program, started
   through python.exe, which Windows allows.

### What to learn next
- HTTP basics and `httpx` (Phase 3, source connectors).
- The adapter design pattern: one interface, many data sources.

---

## Phase 3 — Data source connectors (2026-12-01)

### What we built
- An adapter interface (`data_sources/base.py`) and a registry that queries all sources in parallel.
- Adapters: manufacturer pages, supplier pages, GeM exports, supplier quotations (CSV/XLSX),
  Tavily/Brave web search, and a synthetic sample catalogue.
- A safe web fetcher, an HTML-to-text converter, an injection detector, a rule-based spec
  extractor with unit conversion, and strict value parsers.
- Labelled synthetic sample data with 8 built-in test scenarios (`sample_data/README.md`).
- 55 new tests (94 total). They use a **fake web** (`httpx.MockTransport`), so no real network is touched.

### Key concepts
- **Adapter pattern:** many different sources behind one common interface.
- **Regular expressions:** patterns for finding text like `90 W` or `₹1,850`. `NUM` in the
  extractor matches numbers including Indian digit grouping (1,85,000).
- **Unit normalisation:** convert to one canonical unit before comparing anything.
- **SSRF (Server-Side Request Forgery):** tricking a server into fetching internal addresses
  (e.g. `169.254.169.254`, the cloud metadata service). We resolve the host and refuse private IPs.
- **robots.txt:** a site's published rules for automated clients. We follow them.
- **Prompt injection:** text in a web page or document that tries to instruct an AI. We
  drop hidden text, flag suspicious lines, and never treat source text as instructions.
- **Mocking:** replacing the real network with a fake one so tests are fast and repeatable.
- **Thread pool:** running several slow I/O tasks (web requests) at the same time.

### Problems & solutions
1. **A "seller" field was used before it existed.** The supplier adapter asked the extractor
   for `seller`, but there was no rule for it, so it would always have fallen back to the
   domain name. Caught while reading the code; added a `seller` rule ("Sold by", "Seller").
2. **The "make" label was too greedy.** "Make in India" would have been read as brand
   "in India". Removed "make" from free-text extraction. Spreadsheet "Make" *columns* are
   still mapped through header aliases, where it's unambiguous.
3. **Quotation tables rarely start at row 1.** Real quotations have a letterhead. The
   reader looks for the first row with 3+ text cells and uses that as the header.

### What to learn next
- How PDFs store text (pages, text blocks), for Phase 5.
- Deduplication and entity matching: are two records the same product? (Phase 4.)

---

## Phase 4 — Product Discovery Agent (2026-12-01)

### What we built
- `BaseAgent`: the common skeleton for every agent (timing, status, errors, review requests, run logging).
- A request parser: free text → `ProcurementRequest`, rule-based with an optional Claude LLM fallback.
- Identity matching (same company? same product?) and a merge step that combines all sources.
- The Product Discovery Agent, plus database persistence and the first real API endpoints.
- 32 new tests (126 total), including a full HTTP flow: parse → create → discover → stored.

### Key concepts
- **Template method pattern:** `BaseAgent.run()` does the common work and calls each agent's own `execute()`.
- **Graceful degradation:** one failed source gives a *partial* result, not a crash.
- **Entity resolution:** deciding whether two records describe the same real thing (model numbers + company names).
- **Noisy-OR:** combining independent evidence: P(all wrong) = Π(1 − reliabilityᵢ).
- **Upsert:** "update if it exists, insert if not", so the same product isn't stored twice.
- **Structured outputs:** forcing the LLM to answer in a JSON schema, then validating with Pydantic.
- **Hallucination guard:** never trust a number from an LLM unless it appears in the source text.
- **Dependency injection** (`Depends`, `dependency_overrides`): tests swap the real DB/sources for fakes.
- **Authentication:** API key header, compared with `hmac.compare_digest` (resists timing attacks).

### Problems & solutions
1. **Re-running discovery stored 2 "new" prices that weren't new.** Found by the end-to-end test.
   *Cause:* the GeM export file has no date, so each read stamped prices with the current time.
   *Fix:* a price read from a file is observed at the **file's date** (`file_timestamp`). The
   general lesson: a timestamp should say when the *data* was captured, not when we read it.
2. **The SDK was newer than the documentation I used** (`anthropic` 2.15). Instead of guessing,
   I inspected the installed method's signature (`inspect.signature`) to confirm `output_config`,
   `betas` and `fallbacks` exist before writing code that uses them.
3. **In-memory SQLite + several sessions.** Each new connection to `sqlite://` is a different
   empty database. *Fix:* `StaticPool`, so all sessions share one connection in tests.

### What to learn next
- How PDFs store text and tables (Phase 5).
- Comparing values across units and sources: tolerance, precision, which source to trust (Phase 5 verification).

---

## Phase 5 — Document processing & Product Verification (2026-12-01)

### What we built
- A secure upload gate, a page-aware PDF reader, a small PDF writer for synthetic samples,
  datasheet and quotation extractors, and an `/api/v1/documents` endpoint.
- Verification services: conflict detection with severity, tolerance-based comparison,
  freshness and outlier checks, variants, and domain-to-manufacturer matching.
- The Product Verification Agent, a `/verify` endpoint, and a second database migration.
- 45 new tests (171 total), including discover → upload PDF → verify through the API.

### Key concepts
- **Magic bytes:** the first bytes of a file reveal its real type. Never trust the extension alone.
- **Zip bomb:** a tiny compressed file that expands to gigabytes. Check the uncompressed size first.
- **Path traversal:** a filename like `../../etc/passwd`. Store files under names *you* generate.
- **Content-addressed storage:** naming a file by its SHA-256 hash gives deduplication for free.
- **Tolerance:** "90 W" and "90.5 W" agree, but 4-star and 5-star never do. Tolerance depends on the attribute.
- **Severity by consequence:** a conflict matters most when it changes a decision (critical).
- **Schema migration on a live database:** add a nullable column, autogenerate, review, `upgrade head`.
- **Naive vs aware datetimes:** SQLite drops time zones, so we treat stored times as UTC (`as_utc`).
- **Validate before side effects:** check all input before writing files or rows.

### Problems & solutions
1. **PyMuPDF blocked → generating test PDFs.** There was no PDF-writing library available, so I
   wrote a ~50-line PDF writer (objects + content streams + xref table), used only for synthetic samples.
2. **Uploaded GeM exports were filtered by search text.** Importing a file should take every row.
   Added `import_all=True`.
3. **Evidence loaded back from the database failed validation.** It had a document *name* but no
   uploaded-document id. A name plus a row number is still traceable, so the rule became
   "url, document_id or document_name".
4. **An invalid GSTIN was reported as "unreadable document" and left a file on disk.** Moved
   form validation before storage, and added a test that checks the upload folder stays empty.
5. **A deprecation warning** (`HTTP_422_UNPROCESSABLE_ENTITY` was renamed). Fixed rather than ignored.

### What to learn next
- Compliance logic: pass/fail/unknown per requirement, with evidence (Phase 6).
- How conflicts should affect compliance: a requirement is only "compliant" if every credible source agrees.

---

## Phase 6 — Specification Compliance Agent (2026-12-01)

### What we built
- `ComplianceAgent`: one finding per requirement per product (compliant / non-compliant /
  unknown), each with evidence, plus a product verdict: eligible, needs review, or rejected.
- Saving to `compliance_results`, a `/compliance` endpoint, and 13 new tests (184 total).

### Key concepts
- **Three-valued logic:** True / False / *Unknown*. "Unknown" is a real answer, not an error,
  and it must never be rounded up to "True".
- **Conservative aggregation:** compliant only if *every* credible source agrees. One
  disagreeing source makes it unknown, because a human must resolve it.
- **Mandatory vs optional requirements:** only mandatory failures reject a product.
- **Reusing logic:** compliance and verification call the same `evaluate()`, so they can never
  disagree about whether 90 W meets ">= 80 W".
- **Avoiding review noise:** once a product is clearly rejected, other unknowns don't change the
  outcome, so they don't create review work.

### Problems & solutions
- None this phase: all tests passed on the first run. I still checked one non-obvious path: the
  weak-source test really uses a `web_search` source (reliability 0.4), so it does exercise the
  low-confidence branch rather than passing by accident.

### What to learn next
- Total cost of ownership: base price, discounts, GST, delivery, why missing ≠ 0 (Phase 7).

---

## Phase 7 — Price & Bid Comparison Agent (2026-12-01)

### What we built
- `costing.py`: an exact total-cost calculator (base, discount, GST, delivery, other charges)
  that records every assumption and lists missing charges instead of zeroing them.
- `BidComparisonAgent`: latest quote per supplier, budget check, staleness, ranking, best quote per product.
- A `/compare` endpoint that skips compliance-rejected products by default. 20 new tests (204 total).

### Key concepts
- **Total cost of ownership vs sticker price:** in the sample data, the ₹1,250 fan really costs
  ₹1,475 per unit, and the ₹1,450 fan (GST-inclusive) is cheaper overall.
- **`Decimal` for money:** floats are binary fractions. `round(1.005, 2)` gives `1.0`, but `Decimal`
  gives the correct `1.01`. Create Decimals from strings (`Decimal(str(x))`), not floats.
- **Explicit assumptions:** if a calculation must assume something, the assumption goes into the output.
- **GST-inclusive vs exclusive:** inclusive means divide out the tax; exclusive means add it on top.
- **Latest observation wins:** price history is kept, but only current prices are compared.
- **Sort keys as tuples:** `(not complete, stale, unit_cost)` sorts by several rules at once.

### Problems & solutions
1. **A test that proved nothing.** My first "Decimal vs float" test used numbers that floats
   *also* round correctly, so it would pass even without Decimal. Replaced it with the textbook
   `1.005` case, where floats really give the wrong paisa. A test must fail if the thing it
   protects is removed.
2. **Files reported as "changed on disk" at the start of the phase.** Before building, I checked
   their timestamps and ran the full test suite. They were my own Phase 6 edits, and everything passed.

### What to learn next
- Multi-criteria decision making: weighted scoring, normalisation, hard constraints vs preferences (Phase 8).

---

## Phase 8 — Product Recommendation Agent + Orchestrator (2026-12-01)

### What we built
- `scoring.py`: priority-based weights and five relative criteria (price, performance, warranty,
  delivery, reliability).
- `RecommendationAgent`: hard filters → transparent scoring → recommended / provisional /
  no-eligible, with advantages, disadvantages, rejected options and a numbers-based explanation.
- `ProcurementOrchestrator`: runs the agent chain, records each step, retries safe failures, and
  stops when a required step fails.
- `/recommend` and `/run` endpoints. 13 new tests (217 total).

### Key concepts
- **Multi-criteria decision making (weighted sum):** normalise each criterion to 0–1, weight, add.
- **Hard constraints vs soft preferences:** compliance is a gate, not a score. A failed product is
  never "outweighed" by a low price.
- **Relative normalisation:** "1.0 = best among the eligible options here".
- **Conservative scoring:** use the least favourable value when sources differ; unknown = 0.
- **Explainability:** show every weight and every score, so anyone can recompute the result.
- **Orchestration:** a coordinator that passes typed outputs between agents and owns retries,
  stopping rules and the execution record. It does no specialist work itself.
- **Retry only what's safe:** only errors marked `retryable` (timeouts, temporary outages) are retried.

### Problems & solutions
1. **"No eligible product" was correct but unhelpful.** With the sample data and a power requirement,
   every option fails or is over budget. I added a hint about options blocked *only* by the
   budget, with their compliance state ("KX-600 meets every requirement at ₹2,798/unit").
2. **Comparing only non-rejected products would have produced misleading reasons.** Rejected products
   would also have shown "no comparable price". So the orchestrator compares *all* quotes, and the
   recommender decides. This also lets the explanation say "cheaper, but rejected because…".
3. **A scratch script couldn't import the project** (`ModuleNotFoundError`). Python looks for imports
   next to the script, not in your current folder. Fixed with `PYTHONPATH=.`.

### What to learn next
- MCP (Model Context Protocol): exposing these capabilities as tools another AI can call (Phase 9).

---

## Phase 9 — MCP server (2026-12-01)

### What we built
- `mcp_server/`: an independent MCP server (official SDK v2) with 6 typed tools, a service layer,
  compact output schemas, uniform error codes, call logging, stdio and bearer-protected HTTP transports.
- `docs/MCP.md`: how Amber connects (local and remote), the tools, the envelope and the error format.
- 11 MCP tests using real clients: in-process, a stdio **subprocess**, and HTTP. 228 tests total.
- Settings now resolve `.env`, the database and folders from the project root.

### Key concepts
- **MCP:** a standard protocol for AI assistants to discover and call tools. Each tool has a name,
  description, input schema and (here) an output schema.
- **Transports:** *stdio* (the client launches us; stdout carries protocol messages, so logs must go to
  stderr) vs *Streamable HTTP* (a network service, so it needs authentication).
- **Type hints → JSON Schema:** `Annotated[int, Field(gt=0)]` becomes `{"type": "integer", "exclusiveMinimum": 0}`,
  which the SDK enforces before our code runs.
- **Tool annotations:** hints like read-only / idempotent / open-world help a client decide how carefully to call a tool.
- **Designing for an AI's context window:** return summaries and ids, with a separate tool for full detail.
- **ASGI middleware:** a wrapper around a web app that sees every request (used here for bearer auth).
- **Service layer:** one internal interface between the outside world (API, MCP) and the agents.

### Problems & solutions
1. **The SDK's major version changed (v2 renamed `FastMCP` to `MCPServer`).** The import error said so
   clearly. Instead of coding from memory, I read the installed package (`inspect.signature`, its
   docstrings and source) and built on what is actually there.
2. **"Circular import" while inspecting the SDK.** I ran Python *inside* the `mcp` package folder, so its
   `types/` sub-package shadowed Python's built-in `types` module. Same root cause as Phase 8's scratch
   script: Python imports from the current/script folder first.
3. **The server would break when launched from another folder.** `.env` and `./procurement.db` were
   relative to the *current* directory. Now they're resolved against the project root, and a test
   launches the server from a temp folder to prove it.
4. **A meaningless assertion** (`A or B`, which was always true) in my own test. Removed it. Tests must be able to fail.

### What to learn next
- Vendor due diligence (GSTIN structure and checksum) and schedule-risk reasoning (Phase 10).

---

## Phase 10 — Vendor Verification & Delivery Risk (2026-12-01)

### What we built
- `gstin.py`: GSTIN validation (format, official check-character algorithm, state code, PAN entity type).
- `VendorVerificationAgent`: per-check status verified / partial / failed / unavailable, a reliability score,
  and review only for real problems.
- `DeliveryRiskAgent`: expected delivery from stated lead times, slack against the deadline, risk levels,
  supplier updates.
- Both run inside the orchestrator and feed the recommendation. 2 new MCP tools (8 total), 2 new API
  endpoints, 25 new tests (253 total).

### Key concepts
- **Check digits:** a character computed from the others, so typos and made-up numbers fail. (GSTIN uses a
  weighted base-36 sum.)
- **"Well-formed" ≠ "verified":** a structurally valid GSTIN may still be cancelled. Reporting it as `partial`
  is the honest middle ground.
- **Four-state status:** verified / partial / failed / unavailable. "Unavailable" is not "passed".
- **Alert fatigue:** if every supplier triggered a review, reviewers would start ignoring them. Review only on real signals.
- **Slack:** deadline − expected date. Negative slack = late.
- **Commitments vs forecasts:** we report what the supplier *stated*, labelled as such. We never forecast.

### Problems & solutions
1. **The new check caught a bug in my own sample data.** The GSTIN I invented in Phase 3 had the wrong
   check character. I corrected it and wrote a separate test for invalid GSTINs.
2. **Earlier tests changed outcome (recommended → provisional).** Before editing any test, I confirmed the only
   reason was QuickAir's missing GSTIN, a scenario planted in the sample data since Phase 3. When a change
   makes old tests fail, first prove the new behaviour is right, then update the tests.
3. **Supplier evidence isn't stored in the database**, so GeM registration was lost when suppliers were
   reloaded. Instead of adding a table, the agent uses the supplier's GeM price observations, which are
   already genuine evidence of a GeM listing.

### What to learn next
- React + TypeScript + Vite + Tailwind; calling an API from a frontend; CORS (Phase 11).

---

## Phase 11 — Frontend (2026-12-01)

### What we built
- A React + TypeScript + Vite + Tailwind web app with the brief's 10 screens, all showing live API data.
- Backend view endpoints (workspace, lists, dashboard, MCP status), review decisions, and CORS. 10 new tests (262 total).
- A complete in-browser check of every screen at desktop and phone width, which found and fixed 8 issues.

### Key concepts
- **Components & props:** small reusable pieces (`Card`, `StatusPill`) instead of copy-pasted HTML.
- **Hooks:** `useState` (component memory), `useEffect` (sync with the outside world), custom hooks (`useApi`).
- **Race conditions in the UI:** if the user switches requests quickly, an old slow response must not
  overwrite the new one. `useApi` tags each fetch with a generation number.
- **Routing & nested routes:** `/requests/:id/...` tabs share one loaded workspace through outlet context.
- **Dev proxy vs CORS:** a proxy makes the browser see one origin. CORS is the server saying which *other*
  origins may call it.
- **Tailwind:** utility classes plus design tokens (`@theme`) for consistent colours.
- **`min-width: 0`:** grid/flex children won't shrink below their content, so wide tables push the page sideways unless allowed to.
- **Strict TypeScript:** `tsc -b` catches wrong field names and missing null checks before the browser does.

### Problems & solutions
1. **Port 8000 was taken.** It was *your* `uvicorn --reload` from Phase 4. I didn't stop it; instead I made the
   frontend's backend address configurable (`BACKEND_URL`) and ran the preview backend on 8001.
2. **A blank first screenshot.** It was taken before React rendered. Reading the page text showed it worked.
3. **Lint warnings fixed, not silenced:** helper exports split from component files (fast refresh), and
   `useApi` rewritten so it doesn't set state synchronously in an effect or read refs during render.
4. **`oxlint` crashed.** The real cause, found in the full error chain: Smart App Control blocking its native `.node` file.
5. **Eight issues found only by using the app in a browser:** cramped requirement rows, a wall-of-text
   explanation, dead links to `.invalid` sample sites, a cut-off button, sideways page scroll, "0 ms",
   label/value spacing, and **duplicate review items on every re-run**. The last one was a real backend bug,
   now fixed and tested.
6. **I broke a Python file with my own edit script** (it wrote a real line break instead of `\n`). The
   test suite caught it immediately ("errors during collection").

### What to learn next
- End-to-end testing and evaluation datasets, measuring accuracy honestly (Phase 12).

---

## Phase 12 — Evaluation, security, Docker, review feedback, documentation (2026-12-01)

### What we built
- **Rate limiting** middleware (per client, per minute, stricter for heavy endpoints).
- **Human decisions that matter:** confirming a conflicting value or approving a supplier changes the next analysis,
  and the reviewer is cited as evidence.
- **Docker:** compose file with PostgreSQL, API, web (nginx) and optional MCP. The migrations were validated as PostgreSQL SQL offline.
- **Real data:** tested the system on real manufacturer and shop pages, which led to 4 extraction fixes plus 1 false-value fix.
- **Evaluation:** an unseen synthetic category + real pages (dev/test split) + timings + MCP reliability → `docs/EVALUATION.md`.
- Documents: models & costs, security, demo script, pitch outline. 282 tests.

### Key concepts
- **Dev set vs test set:** data you tuned on gives optimistic scores. Report the *untouched* test set as the real score.
- **Precision vs recall:** "of what I extracted, how much was right" vs "of what was there, how much did I find".
  For procurement, precision matters more: a wrong value is worse than a missing one, which shows up as "unknown".
- **Hallucination check without an LLM:** every extracted value must appear in the source line it cites.
- **Regression guard:** guarantees that must always hold, plus floors that must not drop.
- **Rate limiting:** sliding window, `429` + `Retry-After`. Shared state between tests causes flaky failures.
- **Offline SQL generation** (`alembic --sql`): check a database schema without having the database.
- **Measured vs estimated:** label every number; never present an estimate as a measurement.

### Problems & solutions
1. **A sample brand I invented in Phase 3 ("Aerovent") is a real fan manufacturer.** Renamed every sample brand to
   coined "Demo" names. A test then caught that "Ventrix Demo" and "Ventrix" are different company keys, which is correct.
2. **Real pages broke assumptions:** labels and values on separate lines, "similar products" carousels mixed into the
   product, "SKU" as the model field, "₹ 4 849.00" with spaces, "price on request". Each became a general rule
   plus a test using *made-up* HTML with the same layout.
3. **A customer-review widget ("1 star 2 stars …") was read as an energy rating.** Free-text star ratings now
   need energy context. This is exactly the kind of error the hallucination check exists for.
4. **The evaluation found a real bug:** PDF evidence quoted the label line without the value. Fixed. Extraction rules
   were **not** tuned after seeing test results, and the report says so.
5. **Escaping traps (three times):** `"\b"` became a backspace and `"\r"` a carriage return inside script strings,
   which silently corrupted a regex and a README line. Lesson: edit code with an editor or raw strings, and scan for
   control characters. A text-mode read even hid one by converting it to a newline.
6. **Rate-limit counters shared across tests** would have made unrelated tests fail at random. A `conftest.py`
   fixture gives every test a fresh limiter.

### What to learn next
- Web-search APIs, so discovery finds real products on its own.
- LLM-assisted extraction measured with this same evaluation (does it raise recall without losing precision?).
- User authentication (OAuth/sessions), and Redis for shared rate limits.
- Running the Docker stack for real, and PostgreSQL `NUMERIC` for money.
