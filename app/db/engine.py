"""Read-only access to the warehouse.

Read-only is enforced by the connection, not only by the SQL guard (defence in depth):
  * SQLite is opened with mode=ro, and a progress handler aborts queries that run past the timeout.
  * Postgres runs every query in a READ ONLY transaction with a statement_timeout.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url

from app.config import get_settings


class QueryError(Exception):
    """The database rejected or aborted a query. The message is safe to show to the model for a repair."""


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    elapsed_ms: float


def _readonly_url(url: str) -> str:
    u = make_url(url)
    if u.get_backend_name() == "sqlite" and u.database and u.database != ":memory:":
        path = u.database.replace("\\", "/")
        return f"sqlite:///file:{path}?mode=ro&uri=true"
    return url


@lru_cache
def warehouse_engine(url: str | None = None) -> Engine:
    url = url or get_settings().warehouse_url
    engine = create_engine(_readonly_url(url), pool_pre_ping=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _on_connect(dbapi_conn: Any, _: Any) -> None:
            dbapi_conn.execute("PRAGMA query_only = ON")

    return engine


def dialect(engine: Engine | None = None) -> str:
    """The warehouse dialect, named the way sqlglot names it (SQLAlchemy says postgresql, sqlglot says postgres)."""
    return sqlglot_dialect((engine or warehouse_engine()).dialect.name)


def sqlglot_dialect(sqlalchemy_name: str) -> str:
    return {"postgresql": "postgres"}.get(sqlalchemy_name, sqlalchemy_name)


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, bytes):
        return v.hex()
    return v


def run_query(
    sql: str, *, engine: Engine | None = None, row_limit: int | None = None, timeout_s: float | None = None
) -> QueryResult:
    settings = get_settings()
    engine = engine or warehouse_engine()
    row_limit = row_limit or settings.row_limit
    timeout_s = timeout_s or settings.query_timeout_s
    start = time.perf_counter()
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                deadline = start + timeout_s
                raw = conn.connection.dbapi_connection
                raw.set_progress_handler(lambda: 1 if time.perf_counter() > deadline else 0, 10_000)  # type: ignore[union-attr]
            elif engine.dialect.name == "postgresql":
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_s * 1000)}"))
            res = conn.execute(text(sql))
            columns = list(res.keys())
            fetched = res.fetchmany(row_limit + 1)
            if engine.dialect.name == "sqlite":
                raw.set_progress_handler(None, 0)  # type: ignore[union-attr]
            conn.rollback()
    except Exception as e:
        msg = str(getattr(e, "orig", None) or e).strip().splitlines()[0]
        if "interrupted" in msg.lower() or "statement timeout" in msg.lower():
            msg = f"query exceeded the {timeout_s:.0f}s time limit; simplify it or aggregate more"
        raise QueryError(msg[:500]) from e
    rows = [[_jsonable(v) for v in r] for r in fetched[:row_limit]]
    return QueryResult(columns, rows, len(fetched) > row_limit, (time.perf_counter() - start) * 1000)


def ping(engine: Engine | None = None) -> bool:
    try:
        with (engine or warehouse_engine()).connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def live_tables(engine: Engine | None = None) -> set[str]:
    return set(inspect(engine or warehouse_engine()).get_table_names())
