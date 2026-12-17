"""Static checks on model-written SQL, done on the parsed syntax tree (sqlglot), never with regexes.

A query passes only if it is a single read-only SELECT over allow-listed tables, calls no dangerous functions,
doesn't read PII columns, and has a row LIMIT (added when missing). Error messages are written to be fed back
to the model so it can repair its own query.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from app.semantic.catalog import Catalog

_WRITE_NODE_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "TruncateTable",
    "Command",
    "Pragma",
    "Attach",
    "Detach",
    "Transaction",
    "Commit",
    "Rollback",
    "Set",
    "Grant",
    "Revoke",
    "Copy",
    "Use",
    "LoadData",
)
WRITE_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, n) for n in _WRITE_NODE_NAMES if isinstance(getattr(exp, n, None), type)
)
BLOCKED_FUNCTIONS = {
    "pg_sleep",
    "sleep",
    "load_extension",
    "readfile",
    "writefile",
    "edit",
    "fts3_tokenizer",
    "randomblob",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "lo_import",
    "lo_export",
    "dblink",
    "dblink_exec",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "set_config",
    "current_setting",
    "query_to_xml",
    "copy",
}
SYSTEM_PREFIXES = ("sqlite_", "pg_", "information_schema")


@dataclass
class GuardResult:
    ok: bool
    sql: str
    errors: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)


def _func_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


def check_sql(
    sql: str, catalog: Catalog, *, dialect: str = "sqlite", row_limit: int = 500, allow_pii: bool = False
) -> GuardResult:
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        return GuardResult(False, sql, ["empty query"])
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.ParseError as e:
        first = str(e).splitlines()[0]
        return GuardResult(False, sql, [f"SQL does not parse: {first[:300]}"])
    if len(statements) != 1:
        return GuardResult(False, sql, ["exactly one statement is allowed"])
    tree = statements[0]
    errors: list[str] = []

    if not isinstance(tree, exp.Query):
        errors.append(f"only SELECT queries are allowed (got {tree.key.upper()})")
    if any(isinstance(n, WRITE_NODES) for n in tree.walk()):
        errors.append("the query must be read-only: no INSERT/UPDATE/DELETE/DDL/PRAGMA/transaction statements")
    if any(isinstance(n, exp.Into) for n in tree.walk()):
        errors.append("SELECT ... INTO is not allowed")

    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    alias_to_table: dict[str, str] = {}
    tables: set[str] = set()
    for t in tree.find_all(exp.Table):
        name = t.name.lower()
        if name in ctes:
            continue
        if t.db or t.catalog:
            errors.append(f"schema-qualified table '{t.sql()}' is not allowed; use plain table names")
        if name.startswith(SYSTEM_PREFIXES):
            errors.append(f"system table '{name}' is not allowed")
        elif name not in catalog.tables:
            errors.append(f"unknown table '{name}'. Available tables: {', '.join(sorted(catalog.tables))}")
        tables.add(name)
        alias_to_table[(t.alias or t.name).lower()] = name

    for f in tree.find_all(exp.Func):
        if _func_name(f) in BLOCKED_FUNCTIONS:
            errors.append(f"function {_func_name(f)}() is not allowed")

    if not allow_pii:
        pii = {t: cols for t, cols in catalog.pii_columns.items() if cols and t in tables}
        for col in tree.find_all(exp.Column):
            cname = col.name.lower()
            owner = alias_to_table.get(col.table.lower()) if col.table else None
            candidates = [owner] if owner else list(pii)
            hit = next((t for t in candidates if t and cname in pii.get(t, set())), None)
            if hit:
                errors.append(f"column {hit}.{cname} is personal data (PII) and cannot be queried")
        for star in tree.find_all(exp.Star):
            parent = star.parent
            qualifier = parent.table.lower() if isinstance(parent, exp.Column) and parent.table else None
            if isinstance(star.parent, exp.Count):
                continue
            owners = [alias_to_table.get(qualifier, qualifier)] if qualifier else list(pii)
            if any(o in pii for o in owners):
                errors.append("SELECT * would expose PII columns; list the columns you need explicitly")
                break

    if errors:
        return GuardResult(False, sql, list(dict.fromkeys(errors)), sorted(tables))

    assert isinstance(tree, exp.Query)
    limit = tree.args.get("limit")
    limited: exp.Query = tree
    if limit is None:
        limited = tree.limit(row_limit)
    else:
        try:
            n = int(limit.expression.this) if isinstance(limit, exp.Limit) else row_limit
        except (TypeError, ValueError, AttributeError):
            n = row_limit
        if n > row_limit:
            limited = tree.limit(row_limit)
    return GuardResult(True, limited.sql(dialect=dialect, pretty=True), [], sorted(tables))
