# Security (brief §14)

| Requirement | Implementation | Where |
|---|---|---|
| Secure uploads | Extension allow-list; real-type check (magic bytes); macro and zip-bomb rejection; files stored under their SHA-256 name; original name kept as data only | `backend/app/services/uploads.py` |
| File size restrictions | Enforced *while reading* (15 MB default) | `uploads.read_limited`, nginx `client_max_body_size` |
| Input validation | Strict Pydantic schemas (`extra="forbid"`), MCP JSON schemas from type hints | `agents/shared/schemas`, `mcp_server/server.py` |
| Authentication | API key header (constant-time compare); MCP over HTTP needs a 16+ character bearer token; stdio is local | `backend/app/api/deps.py`, `mcp_server/server.py` |
| Rate limiting | Per client per minute; stricter for heavy endpoints; `429` + `Retry-After` | `backend/app/middleware/rate_limit.py` |
| Error handling | Agents never crash the pipeline (structured errors); readable API errors; MCP tool errors with codes | `agents/shared/base_agent.py` |
| API protection | CORS restricted to the frontend origin; nginx security headers; no credentials in `/health` | `backend/app/main.py`, `frontend/nginx.conf` |
| Safe external content | SSRF guard (private/loopback/metadata IPs blocked, re-checked on redirects); robots.txt; 401/403 never bypassed; size/type limits | `data_sources/http.py` |
| Prompt-injection protection | Hidden HTML dropped; instruction-like text flagged as a warning; LLM input wrapped as data with a guard prompt; LLM numbers must appear in the source text; MCP outputs carry an "untrusted text" note | `data_sources/html_text.py`, `data_sources/safety.py`, `agents/shared/llm.py` |
| Execution logs | Every agent run (`agent_runs`), MCP call (`mcp_tool_logs`) and human decision (`human_reviews`) is stored | `backend/app/services/run_logger.py` |
| No automatic purchasing | No tool or endpoint places orders; recommendations say so | throughout |

## Known gaps before production

* One shared API key and the frontend key is visible in the browser bundle. This needs real user login, roles,
  and server-side sessions (the `users` table exists but isn't used).
* Rate-limit counters are per process. With several workers or servers, use Redis.
* MCP HTTP uses one shared token (no per-client identity or OAuth).
* Run behind HTTPS (a reverse proxy) in any networked deployment.
