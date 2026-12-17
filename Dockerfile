# syntax=docker/dockerfile:1.7

# ---- 1. web UI ----
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- 2. Python dependencies (cached separately from the code) ----
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS deps
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --extra embeddings --no-install-project

# ---- 3. runtime ----
FROM python:3.12-slim-bookworm AS runtime
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    FASTEMBED_CACHE_PATH=/opt/models LOG_JSON=true \
    WAREHOUSE_URL=sqlite:////app/data/erp.db APP_DB_PATH=/app/data/app.db
RUN useradd --create-home --uid 10001 ledgerlens
WORKDIR /app
COPY --from=deps /opt/venv /opt/venv
COPY app/ app/
COPY evals/ evals/
COPY --from=web /web/dist web/dist
# Bake the embedding model and the sample warehouse into the image: no downloads at start-up.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')" \
 && python -m app.db.seed \
 && chown -R ledgerlens /app/data /opt/models
USER ledgerlens
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
