"""Runs the graph for the API (streamed, resumable threads) and for evals (blocking), and saves each run's trace."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import structlog
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agent.graph import UI_ROWS, AgentDeps, build_graph
from app.config import Settings, get_settings
from app.db.engine import warehouse_engine
from app.llm.prompts import PROMPT_VERSION
from app.llm.providers import StructuredLLM, get_llm
from app.observability import metrics
from app.observability.tracing import end_trace, get_trace, start_trace
from app.retrieval.hybrid import get_retriever
from app.semantic.catalog import load_catalog
from app.store import Store, get_store

Event = dict[str, Any]
log = structlog.get_logger(__name__)


def _public(node: str, update: dict[str, Any]) -> dict[str, Any]:
    """What the UI sees of a node's state update."""
    u = dict(update or {})
    u.pop("history", None)
    if node == "execute" and u.get("result"):
        r = u["result"]
        u["result"] = {**r, "rows": r["rows"][:UI_ROWS]}
    return u


class AgentService:
    def __init__(self, deps: AgentDeps, store: Store, checkpointer: Any = None) -> None:
        self.deps = deps
        self.store = store
        self.graph = build_graph(deps, checkpointer or InMemorySaver())

    # ---------- streaming (API) ----------
    def ask(self, question: str, thread_id: str | None = None, require_approval: bool | None = None) -> Iterator[Event]:
        thread_id = thread_id or uuid.uuid4().hex
        run_id = uuid.uuid4().hex
        start_trace(run_id, question, thread_id)
        approval = self.deps.settings.require_approval if require_approval is None else require_approval
        yield {"type": "run", "data": {"run_id": run_id, "thread_id": thread_id}}
        yield from self._stream({"run_id": run_id, "question": question, "require_approval": approval}, thread_id)

    def resume(self, thread_id: str, decision: dict[str, Any]) -> Iterator[Event]:
        state = self.graph.get_state(self._config(thread_id))
        if not state.next:
            yield {"type": "error", "data": {"message": "Nothing is waiting for approval in this conversation."}}
            return
        run_id = state.values.get("run_id")
        start_trace(run_id, state.values.get("question", ""), thread_id)
        yield {"type": "run", "data": {"run_id": run_id, "thread_id": thread_id}}
        yield from self._stream(Command(resume=decision), thread_id)

    def _config(self, thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}

    def _stream(self, payload: Any, thread_id: str) -> Iterator[Event]:
        config = self._config(thread_id)
        try:
            for chunk in self.graph.stream(payload, config, stream_mode="updates"):
                for node, update in chunk.items():
                    if node == "__interrupt__":
                        value = update[0].value if update else {}
                        yield {"type": "approval_required", "data": value}
                    else:
                        yield {"type": "step", "node": node, "data": _public(node, update)}
        except Exception as e:  # never leave the client hanging
            log.exception("agent.run_failed", thread_id=thread_id)
            state = self.graph.get_state(config).values
            self._save(state, thread_id, status="error", error=f"{type(e).__name__}: {e}")
            yield {"type": "error", "data": {"message": "Something went wrong while answering. The error was logged."}}
            return
        snap = self.graph.get_state(config)
        values = snap.values
        status = "awaiting_approval" if snap.next else values.get("status", "done")
        summary = self._save(values, thread_id, status=status)
        yield {"type": "final", "data": summary}

    # ---------- blocking (evals, scripts) ----------
    def run(self, question: str) -> dict[str, Any]:
        events = list(self.ask(question, require_approval=False))
        final = next((e["data"] for e in events if e["type"] == "final"), None)
        if final is None:
            return {"status": "error", "error": next((e["data"]["message"] for e in events if e["type"] == "error"), "unknown")}
        thread_id = next(e["data"]["thread_id"] for e in events if e["type"] == "run")
        values = self.graph.get_state(self._config(thread_id)).values
        return {**final, "result": values.get("result"), "answer": values.get("answer")}

    # ---------- persistence ----------
    def _save(self, values: dict[str, Any], thread_id: str, *, status: str, error: str | None = None) -> dict[str, Any]:
        run_id = values.get("run_id") or "unknown"
        trace = get_trace(run_id)
        totals = trace.totals
        result = values.get("result") or {}
        run = {
            "run_id": run_id,
            "thread_id": thread_id,
            "created_at": trace.created_at,
            "question": values.get("question", trace.question),
            "status": status,
            "sql": values.get("sql"),
            "error": error or values.get("error"),
            "model": trace.model or self.deps.llm.model_name,
            "prompt_version": PROMPT_VERSION,
            "attempts": values.get("attempts", 0),
            "row_count": result.get("row_count"),
            "total_ms": totals["total_ms"],
            "input_tokens": totals["input_tokens"],
            "output_tokens": totals["output_tokens"],
            "cost_usd": totals["cost_usd"],
            "tables": values.get("tables") or [],
        }
        self.store.save_run(run, trace.spans)
        if status != "awaiting_approval":
            end_trace(run_id)
            metrics.RUNS.labels(status).inc()
            metrics.RUN_LATENCY.observe(totals["total_ms"] / 1000)
        return {**run, "llm_calls": totals["llm_calls"], "answer": values.get("answer"), "plan": values.get("plan")}


def make_service(
    settings: Settings | None = None, llm: StructuredLLM | None = None, *, persistent: bool = True, store: Store | None = None
) -> AgentService:
    settings = settings or get_settings()
    deps = AgentDeps(
        llm=llm or get_llm(),
        retriever=get_retriever(),
        catalog=load_catalog(),
        engine=warehouse_engine(settings.warehouse_url),
        settings=settings,
    )
    checkpointer: Any = None
    if persistent:
        from langgraph.checkpoint.sqlite import SqliteSaver

        settings.app_db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(settings.app_db_path.with_name("checkpoints.db")), check_same_thread=False)
        checkpointer = SqliteSaver(conn)
    return AgentService(deps, store or get_store(), checkpointer)


@lru_cache
def get_service() -> AgentService:
    return make_service()
