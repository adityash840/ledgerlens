"""Per-run tracing: every graph node, LLM call and SQL execution becomes a span with timing, tokens and cost.

Traces are kept in the app store (viewable in the UI and at /api/runs/{id}) and mirrored to Prometheus.
LangSmith tracing also works out of the box: set LANGSMITH_TRACING=true and LANGSMITH_API_KEY.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.llm.cost import cost_usd
from app.observability import metrics


@dataclass
class Trace:
    run_id: str
    question: str
    thread_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    t0: float = field(default_factory=time.perf_counter)
    spans: list[dict[str, Any]] = field(default_factory=list)
    model: str | None = None

    def _now_ms(self) -> float:
        return round((time.perf_counter() - self.t0) * 1000, 2)

    @contextmanager
    def span(self, name: str, kind: str = "node", **detail: Any) -> Iterator[dict[str, Any]]:
        s: dict[str, Any] = {"name": name, "kind": kind, "started_ms": self._now_ms(), "status": "ok", "detail": dict(detail)}
        start = time.perf_counter()
        try:
            yield s
        except Exception as e:
            s["status"] = "error"
            s["detail"]["error"] = str(e)[:300]
            raise
        finally:
            s["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
            self.spans.append(s)

    def record_llm(
        self,
        *,
        step: str,
        model: str,
        started_ms: float,
        duration_ms: float,
        input_tokens: int,
        output_tokens: int,
        ok: bool,
        error: str | None = None,
    ) -> None:
        cost = cost_usd(model, input_tokens, output_tokens)
        self.model = model
        self.spans.append(
            {
                "name": f"llm:{step}",
                "kind": "llm",
                "started_ms": started_ms,
                "duration_ms": round(duration_ms, 2),
                "status": "ok" if ok else "error",
                "model": model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_usd": round(cost, 6),
                "detail": {"error": error} if error else {},
            }
        )
        metrics.LLM_CALLS.labels(model, step, "ok" if ok else "error").inc()
        metrics.LLM_TOKENS.labels(model, "input").inc(input_tokens)
        metrics.LLM_TOKENS.labels(model, "output").inc(output_tokens)
        metrics.LLM_COST.labels(model).inc(cost)
        metrics.LLM_LATENCY.labels(model, step).observe(duration_ms / 1000)

    @property
    def totals(self) -> dict[str, Any]:
        llm = [s for s in self.spans if s["kind"] == "llm"]
        return {
            "input_tokens": sum(s.get("input_tokens") or 0 for s in llm),
            "output_tokens": sum(s.get("output_tokens") or 0 for s in llm),
            "cost_usd": round(sum(s.get("cost_usd") or 0 for s in llm), 6),
            "llm_calls": len(llm),
            "total_ms": self._now_ms(),
        }


_active: dict[str, Trace] = {}


def start_trace(run_id: str, question: str, thread_id: str | None) -> Trace:
    t = _active.get(run_id)
    if t is None:
        t = _active[run_id] = Trace(run_id, question, thread_id)
    return t


def get_trace(run_id: str) -> Trace:
    return _active.get(run_id) or start_trace(run_id, "", None)


def end_trace(run_id: str) -> Trace | None:
    return _active.pop(run_id, None)
