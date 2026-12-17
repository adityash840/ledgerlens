"""Verified SQL (few-shot examples, gold eval queries) is written once in SQLite syntax and translated here.

sqlglot does most of the work; this adds the rewrites it doesn't do, e.g. SQLite's julianday() date arithmetic.
"""

from __future__ import annotations

from collections.abc import Callable

import sqlglot
from sqlglot import exp


def _rewrite_for(target: str) -> Callable[[exp.Expression], exp.Expression]:
    def fix(node: exp.Expression) -> exp.Expression:
        # julianday(x) - julianday(y)  ->  CAST(x AS DATE) - CAST(y AS DATE)   (integer days in Postgres)
        if target == "postgres" and isinstance(node, exp.Anonymous) and str(node.name).lower() == "julianday":
            return exp.Cast(this=node.expressions[0], to=exp.DataType.build("date"))
        return node

    return fix


def to_dialect(sql: str, target: str, *, pretty: bool = True) -> str:
    if target == "sqlite":
        return sql
    tree = sqlglot.parse_one(sql, read="sqlite").transform(_rewrite_for(target))
    return tree.sql(dialect=target, pretty=pretty)
