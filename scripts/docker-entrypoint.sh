#!/bin/sh
# Container start-up: apply database migrations, then start the requested service.
set -e
python -m alembic upgrade head
case "$1" in
  api) exec python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --proxy-headers ;;
  mcp) exec python -m mcp_server.server --transport http --host 0.0.0.0 --port 8765 ;;
  *)   exec "$@" ;;
esac
