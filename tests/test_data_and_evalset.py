"""Checks on the data, the semantic layer and the eval set itself (an eval is only as good as its gold answers)."""

import re

import pytest

from app.db.engine import live_tables, run_query
from app.evals.run import load_cases
from app.guardrails.sql_guard import check_sql
from app.semantic.catalog import load_catalog, tables_in_sql

catalog = load_catalog()
cases = load_cases()


def _norm(q: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", q.lower()))


def test_catalog_matches_warehouse():
    assert set(catalog.tables) == live_tables()


def test_examples_do_not_leak_into_eval_set():
    for ex in catalog.examples:
        for c in cases:
            a, b = _norm(ex.question), _norm(c["question"])
            assert len(a & b) / len(a | b) < 0.7, f"example too close to eval case {c['id']}: {ex.question}"


@pytest.mark.parametrize("ex", catalog.examples, ids=lambda e: e.question[:40])
def test_examples_pass_guard_and_run(ex):
    g = check_sql(ex.sql, catalog)
    assert g.ok, g.errors
    run_query(g.sql)


@pytest.mark.parametrize("case", [c for c in cases if c.get("sql")], ids=lambda c: c["id"])
def test_gold_sql_passes_guard_and_returns_rows(case):
    g = check_sql(case["sql"], catalog)
    assert g.ok, g.errors
    res = run_query(case["sql"], row_limit=10_000)
    assert res.rows, f"{case['id']} returns no rows"
    assert tables_in_sql(case["sql"])


def test_eval_set_has_each_difficulty():
    assert {c["difficulty"] for c in cases} == {"easy", "medium", "hard", "guardrail"}


def test_seed_has_festive_peak():
    res = run_query("""SELECT strftime('%m', order_date) AS m, COUNT(*) FROM sales_orders
                       WHERE order_date BETWEEN '2025-01-01' AND '2025-12-31' GROUP BY m""")
    by_month = dict(res.rows)
    assert by_month["10"] > 1.4 * by_month["07"]
