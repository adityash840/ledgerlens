"""The Postgres path: dialect naming and few-shot examples transpiled from SQLite (regression tests)."""

import pytest

from app.db.dialects import to_dialect
from app.db.engine import sqlglot_dialect
from app.guardrails.sql_guard import check_sql
from app.llm.prompts import sql_messages
from app.retrieval.hybrid import Retrieved
from app.semantic.catalog import load_catalog

catalog = load_catalog()


def test_sqlalchemy_names_map_to_sqlglot_names():
    assert sqlglot_dialect("postgresql") == "postgres"
    assert sqlglot_dialect("sqlite") == "sqlite"


def test_examples_are_transpiled_for_postgres():
    ex = next(e for e in catalog.examples if "strftime" in e.sql)
    msgs = sql_messages(
        question="q", catalog=catalog, retrieved=Retrieved(["sales_orders"], [], [ex]), dialect="postgres", history=[]
    )
    text = str(msgs[-1].content)
    assert "strftime" not in text.lower()
    assert "PostgreSQL" in str(msgs[0].content)


@pytest.mark.parametrize("ex", catalog.examples, ids=lambda e: e.question[:40])
def test_every_example_passes_the_postgres_guard(ex):
    pg = to_dialect(ex.sql, "postgres")
    assert "julianday" not in pg.lower()
    g = check_sql(pg, catalog, dialect="postgres")
    assert g.ok, g.errors
