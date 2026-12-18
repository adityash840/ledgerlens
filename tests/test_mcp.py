"""The MCP server, driven through the SDK's in-process client (offline: fake LLM, seeded SQLite)."""

from __future__ import annotations

import pytest
from mcp import Client

from app.mcp_server import MCP_MAX_ROWS, mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def text_of(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


async def test_lists_read_only_tools_and_resources():
    async with Client(mcp) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
        assert set(tools) == {"ask_erp", "find_tables", "describe_tables", "run_sql"}
        assert all(t.annotations and t.annotations.read_only_hint for t in tools.values())
        assert tools["run_sql"].input_schema["required"] == ["sql"]
        uris = {str(r.uri) for r in (await c.list_resources()).resources}
        assert uris == {"ledgerlens://schema", "ledgerlens://metrics"}


async def test_ask_erp_runs_the_agent():
    async with Client(mcp) as c:
        r = await c.call_tool("ask_erp", {"question": "Number of orders by sales channel in Q3 2025"})
        assert not r.is_error
        out = r.structured_content
        assert out["status"] == "done" and out["answer"]
        assert out["result"]["row_count"] == 3 and len(out["result"]["columns"]) == 2
        assert out["run_id"]


async def test_find_and_describe_tables():
    async with Client(mcp) as c:
        found = (await c.call_tool("find_tables", {"query": "overdue invoices by customer"})).structured_content
        assert "invoices" in found["tables"]
        text = text_of(await c.call_tool("describe_tables", {"tables": ["customers"]}))
        assert "customer_id" in text and "[PII - do not select]" in text
        bad = await c.call_tool("describe_tables", {"tables": ["nope"]})
        assert bad.is_error and "Unknown table" in text_of(bad)


async def test_run_sql_runs_a_select_with_row_cap():
    async with Client(mcp) as c:
        r = await c.call_tool("run_sql", {"sql": "SELECT order_id FROM sales_orders"})
        assert not r.is_error
        out = r.structured_content
        assert len(out["rows"]) == MCP_MAX_ROWS and out["truncated"] is True
        assert "LIMIT" in out["sql"].upper()


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("DELETE FROM customers", "only SELECT"),
        ("SELECT email FROM customers", "PII"),
        ("SELECT * FROM sqlite_master", "system table"),
        ("SELECT 1; SELECT 2", "exactly one statement"),
    ],
)
async def test_run_sql_guardrails_reject_with_reasons(sql, reason):
    async with Client(mcp) as c:
        r = await c.call_tool("run_sql", {"sql": sql})
        assert r.is_error and "rejected by the guardrails" in text_of(r) and reason in text_of(r)


async def test_resources_read():
    async with Client(mcp) as c:
        schema = (await c.read_resource("ledgerlens://schema")).contents[0].text
        assert "sales_orders" in schema and "SQL dialect: sqlite" in schema
        metrics = (await c.read_resource("ledgerlens://metrics")).contents[0].text
        assert "revenue" in metrics.lower()
