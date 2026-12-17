import pytest

from app.guardrails.sql_guard import check_sql
from app.semantic.catalog import load_catalog

catalog = load_catalog()


def ok(sql: str, **kw) -> str:
    r = check_sql(sql, catalog, **kw)
    assert r.ok, r.errors
    return r.sql


def blocked(sql: str, **kw) -> list[str]:
    r = check_sql(sql, catalog, **kw)
    assert not r.ok, f"expected block: {sql}"
    return r.errors


def test_plain_select_passes_and_gets_limit():
    out = ok("SELECT name FROM customers")
    assert "LIMIT 500" in out


def test_existing_small_limit_is_kept_and_large_one_capped():
    assert "LIMIT 5" in ok("SELECT name FROM customers LIMIT 5")
    assert "LIMIT 500" in ok("SELECT name FROM customers LIMIT 100000")


def test_cte_and_joins_pass():
    ok("""WITH t AS (SELECT customer_id, COUNT(*) n FROM sales_orders GROUP BY customer_id)
          SELECT c.name, t.n FROM t JOIN customers c ON c.customer_id = t.customer_id""")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM sales_orders",
        "UPDATE products SET list_price = 1",
        "INSERT INTO regions VALUES (9, 'X')",
        "DROP TABLE customers",
        "CREATE TABLE x (a int)",
        "ATTACH DATABASE 'evil.db' AS evil",
        "PRAGMA writable_schema = 1",
    ],
)
def test_writes_and_ddl_are_blocked(sql):
    blocked(sql)


def test_multiple_statements_blocked():
    assert "exactly one statement" in blocked("SELECT 1; DELETE FROM customers")[0]


def test_unknown_and_system_tables_blocked():
    assert any("unknown table" in e for e in blocked("SELECT * FROM secrets"))
    assert any("system table" in e for e in blocked("SELECT name FROM sqlite_master"))


def test_dangerous_functions_blocked():
    assert any("load_extension" in e for e in blocked("SELECT load_extension('x') FROM regions"))
    assert any("pg_sleep" in e for e in blocked("SELECT pg_sleep(10) FROM regions", dialect="postgres"))


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT email FROM customers",
        "SELECT c.phone FROM customers c",
        "SELECT name, salary FROM employees",
        "SELECT * FROM customers",
        "SELECT c.* FROM customers c",
        "SELECT o.order_id, c.email FROM sales_orders o JOIN customers c ON c.customer_id = o.customer_id",
    ],
)
def test_pii_blocked(sql):
    assert any("PII" in e for e in blocked(sql))


def test_pii_allowed_when_configured_and_count_star_fine():
    ok("SELECT email FROM customers", allow_pii=True)
    ok("SELECT COUNT(*) FROM customers")
    ok("SELECT * FROM regions")


def test_unparseable_sql_gives_repairable_message():
    errs = blocked("SELEC name FROM customers")
    assert errs and len(errs[0]) < 400
