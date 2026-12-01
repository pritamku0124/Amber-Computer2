# One-time backend setup on Windows. Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = 'Stop'

if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --upgrade pip -q

# Build SQLAlchemy without compiled extensions (Smart App Control blocks them).
$env:DISABLE_SQLALCHEMY_CEXT = '1'
.\.venv\Scripts\python.exe -m pip install --no-binary sqlalchemy -r backend\requirements.txt -q

if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host 'Created .env from .env.example' }

.\.venv\Scripts\python.exe -c "import fastapi, sqlalchemy, pypdf, mcp; print('Setup OK')"
