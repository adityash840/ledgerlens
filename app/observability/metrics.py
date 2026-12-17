"""Prometheus metrics, served at /metrics."""

from prometheus_client import Counter, Histogram

RUNS = Counter("ledgerlens_runs_total", "Agent runs by final status", ["status"])
RUN_LATENCY = Histogram("ledgerlens_run_seconds", "End-to-end agent run latency", buckets=(0.5, 1, 2, 4, 8, 15, 30, 60))
LLM_CALLS = Counter("ledgerlens_llm_calls_total", "LLM calls", ["model", "step", "outcome"])
LLM_TOKENS = Counter("ledgerlens_llm_tokens_total", "LLM tokens", ["model", "direction"])
LLM_COST = Counter("ledgerlens_llm_cost_usd_total", "Estimated LLM spend in USD", ["model"])
LLM_LATENCY = Histogram("ledgerlens_llm_seconds", "LLM call latency", ["model", "step"], buckets=(0.25, 0.5, 1, 2, 4, 8, 16, 32))
SQL_LATENCY = Histogram(
    "ledgerlens_sql_seconds", "Warehouse query latency", buckets=(0.005, 0.02, 0.05, 0.1, 0.25, 0.5, 1, 5, 15)
)
GUARD_BLOCKS = Counter("ledgerlens_guard_blocks_total", "Requests or queries stopped by a guardrail", ["stage", "category"])
REPAIRS = Counter("ledgerlens_sql_repairs_total", "SQL self-repair attempts", ["reason"])
