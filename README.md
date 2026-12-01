# Procurement Intelligence System

AI-powered, multi-agent procurement intelligence for construction companies.
Built for the **Amber General Intelligence Hackathon — Track 03: Vertical Agents**.

It discovers products, verifies their specifications against sources, compares
suppliers on total cost, and recommends the best-value option, with evidence and a
confidence score for every claim. The same capabilities are exposed to **Amber**
through an MCP server.

> Status: **all 12 phases complete**. 282 automated tests. Measured results: [docs/EVALUATION.md](docs/EVALUATION.md).

## Quick start (Windows, local dev)

```powershell
# from the repo root
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
.\.venv\Scripts\python.exe -m alembic upgrade head   # create/upgrade the database
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```

Open http://127.0.0.1:8000/docs for the interactive API.

### Web app (second terminal)

```powershell
cd frontend
npm install                 # first time only
npm run dev                 # http://localhost:5173 (proxies /api to the backend on :8000)
```

`frontend/.env.development.local` holds `VITE_API_KEY` (git-ignored; must match `API_KEY` in `.env`).

## Connect Amber (MCP)

```powershell
.\.venv\Scripts\python.exe -m mcp_server.server                     # stdio (local)
.\.venv\Scripts\python.exe -m mcp_server.server --transport http    # HTTP (needs MCP_API_KEY)
```

Tools: `search_products`, `verify_product`, `check_compliance`, `compare_products`, `recommend_product`,
`get_product_sources`, `assess_vendor`, `assess_delivery_risk`. Full instructions: [docs/MCP.md](docs/MCP.md).

## Configuration

Copy `.env.example` to `.env` (the setup script does this). Key settings:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLite locally; PostgreSQL in Docker/production |
| `LLM_PROVIDER` | `none` / `openai` / `gemini` / `anthropic`. The system works with `none` |
| `SEARCH_PROVIDER` | `none` / `tavily` / `brave`, for optional web search discovery |

## Documentation

| Document | What's in it |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Design, every component, phase table, honest limitations |
| [EVALUATION.md](docs/EVALUATION.md) | Measured accuracy (unseen synthetic set + real web pages), response times, MCP reliability |
| [MCP.md](docs/MCP.md) | Connecting Amber: tools, result format, local and remote setup |
| [MODELS_AND_COSTS.md](docs/MODELS_AND_COSTS.md) | Which models do what, cost per run, measured timings, hosting |
| [SECURITY.md](docs/SECURITY.md) | Security controls and known gaps |
| [DEMO.md](docs/DEMO.md) · [PITCH.md](docs/PITCH.md) | Demo script · 9-slide pitch outline |
| [LEARNING_LOG.md](docs/LEARNING_LOG.md) | What was built and learned in each phase |
| [sample_data/README.md](sample_data/README.md) | How the synthetic sample data was made |

## Docker (PostgreSQL)

```powershell
copy .env.example .env      # then edit secrets
docker compose up --build   # web http://localhost:8080 · API :8000 · add --profile mcp for MCP over HTTP
```

(Written and validated, but not yet run on the development machine, which has no Docker. See ARCHITECTURE.md §25.)

## Evaluation

```powershell
.\.venv\Scripts\python.exe scripts\run_evaluation.py            # writes docs/EVALUATION.md (needs internet for real pages)
.\.venv\Scripts\python.exe scripts\run_evaluation.py --offline
```

## Repository layout

See [docs/ARCHITECTURE.md §4](docs/ARCHITECTURE.md#4-folder-responsibilities).

## Known environment notes

* **Windows Smart App Control** blocks some unsigned native Python extensions.
  SQLAlchemy is installed as pure Python, and PDFs are read with `pypdf` instead of
  PyMuPDF. `scripts/setup.ps1` handles this.
