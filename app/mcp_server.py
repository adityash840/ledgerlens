"""MCP server: lets Claude Desktop, Claude Code, Cursor or any MCP client use LedgerLens as a set of tools.

Tools
  ask_erp          the full agent: question -> checked SQL -> result -> explanation (calls the LLM)
  find_tables      hybrid schema search over the semantic layer (no LLM)
  describe_tables  columns, meanings and join keys for named tables (no LLM)
  run_sql          run your own SELECT through the same guardrails and read-only connection the agent uses

Resources
  ledgerlens://schema    every table, its columns and joins (PII columns marked)
  ledgerlens://metrics   business metric definitions

Every tool is read-only. run_sql goes through the sqlglot guard (one SELECT, known tables, no PII, row limit),
so an MCP client gets the same safety as the agent itself.

    ledgerlens-mcp                                   # stdio, for Claude Desktop / Claude Code
    ledgerlens-mcp --transport streamable-http       # http://127.0.0.1:8001/mcp
"""

from __future__ import annotations

import argparse
import sys
from typing import Annotated, Any

import anyio
import structlog
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from app.agent.service import get_service
from app.config import get_settings
from app.db.engine import QueryError, dialect, run_query, warehouse_engine
from app.guardrails.sql_guard import check_sql
from app.logging_setup import configure_logging
from app.retrieval.hybrid import get_retriever
from app.semantic.catalog import load_catalog

log = structlog.get_logger("ledgerlens.mcp")

# Rows returned to an MCP client. Kept small: the rows land in the calling model's context window.
MCP_MAX_ROWS = 50
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

mcp = MCPServer(
    name="ledgerlens",
    title="LedgerLens ERP analytics",
    version="1.0.0",
    instructions=(
        "Read-only analytics over an Indian electronics distributor's ERP (2024-2025): customers, products, "
        "sales orders, invoices, payments, inventory, suppliers and purchase orders. Amounts are in INR. "
        "For a business question, call ask_erp. To write SQL yourself, call find_tables, then describe_tables, "
        "then run_sql; run_sql rejects writes, unknown tables and personal data (PII) and explains why."
    ),
)


# ---------- result types (sent as structured content and as text) ----------
class TableResult(BaseModel):
    sql: str = Field(description="The query that ran, with the row limit applied.")
    columns: list[str]
    rows: list[list[Any]] = Field(description=f"At most {MCP_MAX_ROWS} rows.")
    row_count: int = Field(description="Rows the query returned (before trimming to the rows shown).")
    truncated: bool = Field(description="True if more rows exist than are shown.")


class AskResult(BaseModel):
    status: str = Field(description="done, clarify, blocked, failed or error.")
    answer: str | None = Field(description="Plain-English answer with the key numbers, or the clarifying question.")
    result: TableResult | None = None
    follow_ups: list[str] = Field(default_factory=list)
    run_id: str | None = Field(default=None, description="Trace id; the full trace is in the LedgerLens UI under Runs.")
    error: str | None = None


class MetricInfo(BaseModel):
    name: str
    definition: str


class ExampleQuery(BaseModel):
    question: str
    sql: str


class FoundTables(BaseModel):
    tables: list[str] = Field(description="Most relevant tables first, plus the tables needed to join them.")
    metrics: list[MetricInfo]
    similar_examples: list[ExampleQuery] = Field(description="Verified question/SQL pairs close to the query.")


def _table(sql: str, columns: list[str], rows: list[list[Any]], truncated: bool) -> TableResult:
    return TableResult(
        sql=sql,
        columns=columns,
        rows=rows[:MCP_MAX_ROWS],
        row_count=len(rows),
        truncated=truncated or len(rows) > MCP_MAX_ROWS,
    )


# ---------- tools ----------
def _ask(question: str) -> AskResult:
    out = get_service().run(question)
    status = out.get("status", "error")
    answer = out.get("answer") or {}
    r = out.get("result") or None
    result = _table(out.get("sql") or "", r["columns"], r["rows"], r["truncated"]) if r and status == "done" else None
    if status == "error" and not answer:
        log.warning("mcp.ask_failed", error=out.get("error"))
        return AskResult(status="error", answer=None, error="The agent could not answer. The error was logged on the server.")
    return AskResult(
        status=status,
        answer=answer.get("answer"),
        result=result,
        follow_ups=answer.get("follow_ups") or [],
        run_id=out.get("run_id"),
        error=out.get("error") if status != "done" else None,
    )


@mcp.tool(title="Ask a business question", annotations=READ_ONLY)
async def ask_erp(
    question: Annotated[str, Field(min_length=1, max_length=1000, description="A plain-English question.")],
) -> AskResult:
    """Answer a business question about the ERP data in plain English.

    LedgerLens finds the relevant tables, writes SQL, checks it against its guardrails, runs it read-only
    (repairing its own mistakes up to 3 times) and explains the result. Example: "Which 5 customers owe us
    the most in overdue invoices?". Takes 5-15 seconds because it calls an LLM.
    """
    return await anyio.to_thread.run_sync(_ask, question)


@mcp.tool(title="Find relevant tables", annotations=READ_ONLY)
def find_tables(
    query: Annotated[str, Field(min_length=1, max_length=1000, description="What you want to analyse.")],
) -> FoundTables:
    """Search the semantic layer (hybrid BM25 + embeddings) for the tables, metric definitions and verified
    example queries relevant to a question. Use it before writing SQL for run_sql. No LLM call."""
    r = get_retriever().retrieve(query)
    return FoundTables(
        tables=r.tables,
        metrics=[MetricInfo(name=m.name, definition=m.definition) for m in r.metrics],
        similar_examples=[ExampleQuery(question=e.question, sql=e.sql) for e in r.examples],
    )


@mcp.tool(title="Describe tables", annotations=READ_ONLY)
def describe_tables(tables: Annotated[list[str], Field(min_length=1, max_length=20, description="Table names.")]) -> str:
    """Columns, their meaning and join keys for the given tables. Columns marked [PII] cannot be queried."""
    catalog = load_catalog()
    names = [t.strip().lower() for t in tables]
    unknown = [t for t in names if t not in catalog.tables]
    if unknown:
        raise ToolError(f"Unknown table(s): {', '.join(unknown)}. Available: {', '.join(sorted(catalog.tables))}")
    return catalog.schema_text(list(dict.fromkeys(names)))


def _run_sql(sql: str) -> TableResult:
    s = get_settings()
    engine = warehouse_engine(s.warehouse_url)
    g = check_sql(sql, load_catalog(), dialect=dialect(engine), row_limit=s.row_limit, allow_pii=s.allow_pii)
    if not g.ok:
        log.info("mcp.sql_rejected", errors=g.errors)
        raise ToolError("Query rejected by the guardrails: " + "; ".join(g.errors))
    try:
        res = run_query(g.sql, engine=engine, row_limit=s.row_limit, timeout_s=s.query_timeout_s)
    except QueryError as e:
        raise ToolError(f"The database returned an error: {e}") from e
    return _table(g.sql, res.columns, res.rows, res.truncated)


@mcp.tool(title="Run a read-only SQL query", annotations=READ_ONLY)
async def run_sql(
    sql: Annotated[str, Field(min_length=1, max_length=20_000, description="One SELECT or WITH ... SELECT query.")],
) -> TableResult:
    """Run one read-only SELECT on the warehouse.

    The query is parsed and checked first: only one SELECT, only catalog tables, no system tables, no
    personal data (customer email/phone), and a row limit is applied. A rejected query returns the reasons,
    so you can fix it and try again. Use the SQL dialect of the warehouse (SQLite locally, Postgres in Docker).
    """
    return await anyio.to_thread.run_sync(_run_sql, sql)


# ---------- resources ----------
@mcp.resource("ledgerlens://schema", name="schema", title="Warehouse schema", mime_type="text/plain")
def schema_resource() -> str:
    """Every table with its columns, meanings and join keys. PII columns are marked."""
    c = load_catalog()
    conventions = "\n".join(f"- {x}" for x in c.conventions)
    return f"SQL dialect: {dialect()}\n\nConventions:\n{conventions}\n\n{c.schema_text(sorted(c.tables))}"


@mcp.resource("ledgerlens://metrics", name="metrics", title="Business metric definitions", mime_type="text/plain")
def metrics_resource() -> str:
    """How LedgerLens defines revenue, margin, overdue receivables and the other business metrics."""
    return "\n\n".join(f"{m.name} (also: {', '.join(m.synonyms)})\n{m.definition}" for m in load_catalog().metrics.values())


# ---------- entry point ----------
def main() -> None:
    ap = argparse.ArgumentParser(description="Run LedgerLens as an MCP server.")
    ap.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    ap.add_argument("--host", default="127.0.0.1", help="Bind address for streamable-http (default: localhost only).")
    ap.add_argument("--port", type=int, default=8001)
    args = ap.parse_args()

    s = get_settings()
    # stdout carries the protocol in stdio mode, so every log line goes to stderr.
    configure_logging(s.log_level, s.log_json, stream=sys.stderr)
    if s.warehouse_url.startswith("sqlite:///"):
        from app.db.seed import seed

        seed(s.warehouse_url)  # no-op when the file exists
    get_retriever()  # load the embedding model before the first call
    log.info("mcp.ready", transport=args.transport, model=s.llm_model, dialect=dialect())
    if args.transport == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
