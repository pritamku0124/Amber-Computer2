# Backend API + MCP server image (same code, different command).
# Build from the repository root:  docker build -f backend/Dockerfile -t procurement-backend .
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first (cached layer while only code changes)
COPY backend/requirements.txt backend/requirements-postgres.txt backend/
RUN pip install -r backend/requirements.txt -r backend/requirements-postgres.txt

# Application code (see .dockerignore for what is excluded: .venv, .env, local DB, uploads, node_modules)
COPY alembic.ini ./
COPY agents agents
COPY backend backend
COPY data_sources data_sources
COPY database database
COPY document_processing document_processing
COPY mcp_server mcp_server
COPY verification verification
COPY sample_data sample_data
COPY scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Run as an unprivileged user, with writable folders for uploads and GeM exports
RUN useradd --create-home --uid 10001 app \
    && mkdir -p storage/uploads storage/gem_exports \
    && chown -R app:app storage \
    && chmod +x /usr/local/bin/docker-entrypoint.sh
USER app

EXPOSE 8000 8765
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["api"]
