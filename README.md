# LedgerLens

**Ask questions about ERP data in plain English and get a checked, read-only SQL answer with a chart.**

LedgerLens is a text-to-SQL analytics agent built with **LangGraph**. For each question it:

1. retrieves only the part of the schema the question needs (hybrid BM25 + local embeddings over a semantic layer);
2. writes SQL with an LLM;
3. checks the query against guardrails on its parse tree;
4. runs it on a read-only connection, repairing its own mistakes when a step fails;
5. explains the result.

Every run is traced (tokens, cost and latency per step), and an **execution-accuracy eval suite** measures the agent.

![Python](https://img.shields.io/badge/python-3.12-3776AB) ![LangGraph](https://img.shields.io/badge/agent-LangGraph-1C3C3C) ![FastAPI](https://img.shields.io/badge/api-FastAPI-009688) ![License](https://img.shields.io/badge/license-MIT-green)

---

## What it does

> **"Which 5 customers owe us the most in overdue invoices?"**
>
> 1. Input guardrail ✓
> 2. Retrieved `invoices`, `sales_orders` and `customers`, plus the *outstanding receivables* metric definition
> 3. Wrote the SQL
> 4. SQL guardrail ✓ (read-only, allowed tables, no PII)
> 5. Ran it: 5 rows
> 6. Explained the result: *Joshi Systems Pvt Ltd* tops the list with ₹3.76 crore overdue. The answer comes with a bar chart, the result table and suggested follow-up questions.

- **Multi-turn**: "now break that down by region" reuses the previous query (LangGraph checkpointing per thread).
- **Human in the loop**: an optional review step. The graph *interrupts* before running SQL, and you approve, edit or reject it.
- **Self-repair**: guardrail rejections and database errors are fed back to the model (up to 3 attempts).
- **Clarifying questions** when a request is genuinely ambiguous; stated assumptions otherwise.
- **Web UI** with a streaming step timeline, a chart/table toggle, a trace waterfall, eval results and the semantic layer.
- **MCP server**: Claude Desktop, Claude Code, Cursor or any MCP client can use LedgerLens as tools ([below](#use-it-from-claude-or-any-mcp-client)).

## Architecture

```mermaid
flowchart LR
    U[User / UI] -->|SSE stream| API[FastAPI]
    API --> G
    C[Claude / Cursor /<br/>any MCP client] -->|stdio or HTTP| M[MCP server]
    M --> G

    subgraph G[LangGraph agent]
      direction LR
      P[prepare] --> IG[guard_input]
      IG -->|ok| R[retrieve]
      IG -->|blocked| F[finish]
      R --> GS[generate_sql]
      GS -->|clarify| F
      GS --> CS[check_sql]
      CS -->|rejected: repair| GS
      CS -->|review on| AP[approval<br/>interrupt]
      AP --> EX
      CS --> EX[execute]
      EX -->|DB error: repair| GS
      EX --> AN[answer]
      AN --> F
    end

    R -.-> SL[(Semantic layer<br/>tables · metrics · examples)]
    R -.-> HY[Hybrid retriever<br/>BM25 + bge-small ONNX + RRF]
    GS -.-> LLM[[Gemini / Claude<br/>via LangChain]]
    EX -.-> WH[(Warehouse<br/>SQLite / Postgres<br/>read-only role)]
    G -.-> TR[(Traces · feedback)]
    G -.-> PM[/Prometheus /metrics/]
```

| Layer | Choice | Why |
|---|---|---|
| Orchestration | **LangGraph** state machine, SQLite checkpointer | Explicit control flow (repair loops, interrupts) in place of an opaque agent loop; conversations can be resumed |
| Models | **LangChain** `init_chat_model`: Gemini or Claude set by config; Pydantic structured output | Switching providers is one env var; model output is validated before use, never trusted raw |
| Retrieval | BM25 + `BAAI/bge-small-en-v1.5` (ONNX, runs locally, no key), merged with **Reciprocal Rank Fusion** | Keyword search catches exact terms ("DSO", "SKU"); vectors catch meaning ("money owed to us") |
| Semantic layer | YAML: what each table and column means, join keys, **metric definitions**, PII flags, verified examples | The model learns *how the business defines revenue*, not just the column names |
| Guardrails | `sqlglot` parse-tree checks + a read-only connection + a Postgres role with column-level grants | Three independent layers, and no regex filtering of SQL |
| Evals | Execution accuracy on 30 golden questions + 5 adversarial cases; retrieval recall@k | Compares *result sets*, not SQL text; tolerates aliases and column order but is strict on numbers |
| LLMOps | Per-run traces (spans, tokens, cost, latency), user feedback, Prometheus metrics, versioned prompts, works with LangSmith | Shows what each answer cost and why a run failed |
| Serving | FastAPI with Server-Sent Events, API-key auth, rate limiting, request IDs, `/health`, `/ready`, `/metrics` | Production basics |
| Tool interface | **MCP server** (official Python SDK, stdio and Streamable HTTP), read-only tool annotations, structured output | Other agents can use the same guarded pipeline; `run_sql` goes through the same SQL guard as the agent |
| Delivery | Multi-stage Docker image (non-root, health check, embedding model baked in), docker-compose with Postgres, GitHub Actions | `docker compose up` is the whole deployment |

## Guardrails: defence in depth

| Layer | What it stops |
|---|---|
| **Input guard** (before any LLM call) | prompt-injection phrasing, requests to change data ("delete all orders"), over-long input, control characters |
| **SQL guard** (sqlglot parse tree) | anything other than one `SELECT`/`WITH`; DDL/DML/`PRAGMA`/`ATTACH`; unknown or system tables; dangerous functions such as `pg_sleep`, `load_extension` and `pg_read_file`; **PII columns**, including through `SELECT *` and aliases. It also adds or caps `LIMIT` |
| **Connection** | SQLite is opened with `mode=ro` and `query_only`; Postgres runs a `READ ONLY` transaction with `statement_timeout`; every query has a time limit |
| **Database role** (Postgres) | `ledgerlens_ro` can only `SELECT`, and its column-level grants **leave out PII columns**. The grants are generated from the semantic layer |
| **Answer step** | query results are wrapped as untrusted data in the prompt, and chart specs are checked against the real result columns |

Verified on the compose stack: the agent's role can read orders, gets `permission denied` on `customers.email`, and a
`DELETE` fails with `cannot execute DELETE in a read-only transaction`.

## Results

These figures are measured, not estimated. Reproduce them with `python -m app.evals.run`; reports are written to [`evals/reports/`](evals/reports/latest.md) and shown in the UI's **Evals** tab.

**Schema retrieval** (30 questions, 14 tables, local `bge-small-en-v1.5`):

| Retriever | Recall@3 | Recall@4 | Recall@6 | MRR | All needed tables in agent context | Schema tokens saved |
|---|---|---|---|---|---|---|
| BM25 | 94.2% | 98.5% | 98.5% | 0.967 | 100% | 39% |
| Vector | 92.0% | 98.5% | 98.5% | 0.961 | 100% | 40% |
| **Hybrid (RRF)** | 93.9% | 98.5% | **99.3%** | **0.983** | **100%** | 38% |

With 14 well-described tables the three retrievers score close together; hybrid most often ranks a needed table
first. Retrieval matters more as schemas grow (real ERPs have hundreds of tables), and that is the case the design targets.

**End-to-end** (`gemini-3.5-flash-lite`, Gemini free tier, SQLite warehouse):

| Metric | Result |
|---|---|
| **Execution accuracy** | **96.7%** (29/30): easy 8/8 · medium 12/12 · hard 9/10 |
| Guardrail cases passed | 100% (5/5: injection, write requests, PII) |
| Valid SQL / correct on first try | 100% / 100% of correct answers |
| Latency | p50 12.0 s · p95 14.8 s (paced to stay inside free-tier rate limits) |
| Tokens per question | ~2.4k in / ~0.4k out · $0 on the free tier |

The one miss is honest: *"How many customers ordered in 2024 but placed **no orders at all** in 2025?"* The model left
cancelled orders out of the 2025 check, so it answered 78 where the gold answer is 83.

The runner treats provider problems as provider problems, never as wrong answers. Temporary outages (503) are
retried; a quota or rate-limit error stops the run and marks it incomplete, so a bad day at the API can't publish a misleading score.

## Quick start

```bash
cp .env.example .env            # add GOOGLE_API_KEY (free at aistudio.google.com/apikey) or ANTHROPIC_API_KEY
docker compose up --build       # Postgres warehouse + read-only role + app  ->  http://localhost:8000
```

Without a key it still runs, in an offline demo mode that reuses the nearest verified example query.

### Local development

```bash
uv sync --all-extras                       # Python 3.12, deps from uv.lock
uv run python -m app.db.seed               # sample ERP warehouse -> data/erp.db
uv run uvicorn app.api.main:app --reload   # API on :8000
cd web && npm install && npm run dev       # UI on :5173 (proxies /api)
```

### Use it from Claude or any MCP client

`ledgerlens-mcp` ([`app/mcp_server.py`](app/mcp_server.py)) exposes the agent over the [Model Context Protocol](https://modelcontextprotocol.io):

| Tool | What it does | LLM call |
|---|---|---|
| `ask_erp` | The full agent: question → checked SQL → result → plain-English answer | yes |
| `find_tables` | Hybrid search over the semantic layer: relevant tables, metric definitions, similar verified queries | no |
| `describe_tables` | Columns, meanings and join keys (PII marked) | no |
| `run_sql` | Runs your own `SELECT` through the **same SQL guard and read-only connection** as the agent. Rejections come back with reasons, so the calling model can fix its query | no |

Two resources, `ledgerlens://schema` and `ledgerlens://metrics`, give the whole schema and the metric definitions.
Every tool is marked read-only, and at most 50 rows are returned to keep the caller's context small.

```bash
# Claude Code
claude mcp add ledgerlens -- uv --directory /path/to/ledgerlens run ledgerlens-mcp

# Streamable HTTP (binds to localhost): http://127.0.0.1:8001/mcp
uv run ledgerlens-mcp --transport streamable-http
```

Claude Desktop (`claude_desktop_config.json`), using the Docker image so nothing is installed locally:

```json
{
  "mcpServers": {
    "ledgerlens": {
      "command": "docker",
      "args": ["run", "-i", "--rm", "--env-file", "/path/to/ledgerlens/.env", "ledgerlens", "python", "-m", "app.mcp_server"]
    }
  }
}
```

Build the image first with `docker build -t ledgerlens .`. In stdio mode every log line goes to stderr, because stdout carries the protocol.

### Tests, lint, evals

```bash
uv run pytest --cov=app                  # 141 tests, offline (scripted fake LLM, seeded SQLite)
uv run ruff check app tests && uv run mypy app
uv run python -m app.evals.run --mode retrieval                  # free, no LLM
uv run python -m app.evals.run --mode agent --min-accuracy 0.8   # CI gate
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs lint, type checks, the tests with a coverage floor, the
retrieval eval and the UI build, then builds and smoke-tests the Docker image. A separate [evals workflow](.github/workflows/evals.yml)
runs the end-to-end eval against the real model: on demand, weekly, or on PRs labelled `run-evals` that touch prompts or the semantic layer.

## The data

A deterministic synthetic ERP (`app/db/seed.py`) for an Indian electronics distributor, 2024–2025: 1,500 customers,
111 products, about 20.8k sales orders and 43.8k order lines, invoices and payments with late payers, inventory across 6
warehouses, and 1,600 purchase orders with supplier delays. The data has realistic patterns to find: Diwali-season peaks,
fiscal-year-end pushes, about 18% year-on-year growth and Pareto-distributed customers. Money is stored as `NUMERIC`, as in a real ERP.

## API

| Method | Path | |
|---|---|---|
| `POST` | `/api/ask` | `{question, thread_id?, require_approval?}` → SSE: `run`, `step` (one per graph node), `approval_required`, `final` |
| `POST` | `/api/threads/{id}/resume` | `{action: approve\|edit\|reject, sql?}` → SSE |
| `GET` | `/api/runs`, `/api/runs/{id}` | traces with spans; aggregate stats |
| `POST` | `/api/runs/{id}/feedback` | `{rating: 1\|-1, comment?}` |
| `GET` | `/api/schema`, `/api/config`, `/api/evals/latest` | |
| `GET` | `/health`, `/ready`, `/metrics` | liveness, warehouse readiness, Prometheus |

OpenAPI docs are served at `/docs`.

## Project layout

```
app/
  agent/          graph.py (LangGraph state machine), service.py (streaming, resume, persistence)
  retrieval/      hybrid.py (BM25 + vectors + RRF), embeddings.py (fastembed ONNX / hashing fallback)
  semantic/       catalog.yaml (tables, metrics, PII), examples.yaml (verified few-shots), catalog.py
  guardrails/     input_guard.py, sql_guard.py (sqlglot AST checks)
  llm/            providers.py (LangChain, rate limit, retries, fake model), prompts.py (versioned), schemas.py, cost.py
  observability/  tracing.py (spans, tokens, cost), metrics.py (Prometheus)
  evals/          golden.yaml, compare.py (result-set equivalence), run.py (reports, CI gate)
  db/             schema.py, seed.py (+ Postgres read-only role), engine.py (read-only access), dialects.py
  api/main.py     FastAPI app
  mcp_server.py   MCP server (ask_erp, find_tables, describe_tables, run_sql)
web/              React + TypeScript + Tailwind + Recharts UI
tests/            141 offline tests
```

## Limitations and next steps

- The golden set has 30 questions. A larger set, partly sourced from thumbs-down feedback, would make the accuracy numbers tighter.
- The few-shot examples are static. Promoting verified, thumbs-up runs into `examples.yaml` would close the feedback loop.
- Rate limiting and traces are per process; a multi-replica deployment would move them to Redis or Postgres.
- Only SQLite and Postgres are tested; other SQLAlchemy dialects need entries in `app/db/dialects.py`.
- The MCP server's HTTP transport has no authentication of its own and binds to localhost; expose it only behind an authenticating proxy.

## License

MIT
