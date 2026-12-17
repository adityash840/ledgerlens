"""The text-to-SQL agent as a LangGraph state machine.

    START -> prepare -> guard_input -+-> retrieve -> generate_sql -> check_sql -+-> [approval] -> execute -> answer -> finish -> END
                                     |                  ^    |                 |                      |
                                     |                  |    +- clarify ------>+                      |
                                     |                  +---- repair (guard or DB error, max N) ------+
                                     +-> finish (blocked)

* Guardrails before the model (input guard) and after it (SQL guard on the parse tree, then a read-only connection).
* Self-repair: guard and database errors are fed back to the model, up to MAX_REPAIR_ATTEMPTS.
* Human in the loop: with require_approval, the graph pauses (interrupt) until the user approves, edits or rejects.
* Memory: a checkpointer keeps each thread's history, so follow-ups like "now by region" work.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import Engine

from app.config import Settings
from app.db.engine import QueryError, dialect, run_query
from app.guardrails.input_guard import check_question
from app.guardrails.sql_guard import check_sql
from app.llm.prompts import answer_messages, sql_messages
from app.llm.providers import LLMError, StructuredLLM
from app.llm.schemas import Answer, SQLPlan
from app.observability import metrics
from app.observability.tracing import Trace, get_trace
from app.retrieval.hybrid import HybridRetriever, Retrieved
from app.semantic.catalog import Catalog

UI_ROWS = 200


class Turn(TypedDict):
    question: str
    sql: str | None
    answer: str | None


class AgentState(TypedDict, total=False):
    run_id: str
    question: str
    require_approval: bool
    history: Annotated[list[Turn], operator.add]
    status: str  # running | blocked | clarify | awaiting_approval | rejected | failed | done
    retrieved: dict[str, Any]
    plan: dict[str, Any]
    sql: str | None
    approved_sql: str | None
    edited: bool
    tables: list[str]
    attempts: int
    error: str | None
    result: dict[str, Any] | None
    answer: dict[str, Any] | None


@dataclass
class AgentDeps:
    llm: StructuredLLM
    retriever: HybridRetriever
    catalog: Catalog
    engine: Engine
    settings: Settings

    @property
    def dialect(self) -> str:
        return dialect(self.engine)


def _say(text: str) -> dict[str, Any]:
    return {"answer": text, "chart": {"type": "none", "x": None, "y": [], "title": None}, "follow_ups": []}


def traced(name: str) -> Callable[[Callable[[AgentState, Trace], dict[str, Any]]], Callable[[AgentState], dict[str, Any]]]:
    def deco(fn: Callable[[AgentState, Trace], dict[str, Any]]) -> Callable[[AgentState], dict[str, Any]]:
        def node(state: AgentState) -> dict[str, Any]:
            trace = get_trace(state["run_id"])
            with trace.span(name, "node") as span:
                out = fn(state, trace)
                if out.get("error"):
                    span["detail"]["error"] = str(out["error"])[:300]
                return out

        node.__name__ = name
        return node

    return deco


def build_graph(deps: AgentDeps, checkpointer: Any = None) -> Any:
    s = deps.settings

    def prepare(state: AgentState) -> dict[str, Any]:
        # A thread keeps its history across turns; everything else starts fresh for each question.
        return {
            "status": "running",
            "retrieved": {},
            "plan": {},
            "sql": None,
            "approved_sql": None,
            "edited": False,
            "tables": [],
            "attempts": 0,
            "error": None,
            "result": None,
            "answer": None,
        }

    @traced("guard_input")
    def guard_input(state: AgentState, trace: Trace) -> dict[str, Any]:
        chk = check_question(state["question"], s.max_question_chars)
        if chk.verdict == "blocked":
            metrics.GUARD_BLOCKS.labels("input", chk.category or "other").inc()
            return {"status": "blocked", "error": chk.reason, "answer": _say(chk.reason or "Blocked.")}
        return {"question": chk.question}

    @traced("retrieve")
    def retrieve(state: AgentState, trace: Trace) -> dict[str, Any]:
        history = state.get("history") or []
        # Follow-ups ("and by region?") carry little meaning alone, so retrieve with the previous question too.
        query = (
            f"{history[-1]['question']} {state['question']}"
            if history and len(state["question"].split()) < 8
            else state["question"]
        )
        r = deps.retriever.retrieve(query)
        return {
            "retrieved": {
                "tables": r.tables,
                "metrics": [m.name for m in r.metrics],
                "examples": [e.question for e in r.examples],
                "ranked": r.ranked_docs,
            }
        }

    def _retrieved(state: AgentState) -> Retrieved:
        rv = state.get("retrieved") or {}
        by_q = {e.question: e for e in deps.catalog.examples}
        return Retrieved(
            rv.get("tables", []),
            [deps.catalog.metrics[m] for m in rv.get("metrics", [])],
            [by_q[q] for q in rv.get("examples", []) if q in by_q],
        )

    @traced("generate_sql")
    def generate_sql(state: AgentState, trace: Trace) -> dict[str, Any]:
        attempts = (state.get("attempts") or 0) + 1
        error = state.get("error")
        msgs = sql_messages(
            question=state["question"],
            catalog=deps.catalog,
            retrieved=_retrieved(state),
            dialect=deps.dialect,
            history=[dict(t) for t in state.get("history") or []],
            previous_sql=state.get("sql") if error else None,
            error=error,
        )
        try:
            plan = deps.llm.structured(SQLPlan, msgs, step="generate_sql" if attempts == 1 else "repair_sql", trace=trace)
        except LLMError as e:
            return {"status": "failed", "attempts": attempts, "error": f"The language model failed: {e}"}
        if plan.needs_clarification and plan.clarification_question and attempts == 1:
            return {
                "status": "clarify",
                "attempts": attempts,
                "plan": plan.model_dump(),
                "answer": _say(plan.clarification_question),
            }
        return {"plan": plan.model_dump(), "sql": plan.sql, "attempts": attempts, "error": None}

    @traced("check_sql")
    def check(state: AgentState, trace: Trace) -> dict[str, Any]:
        g = check_sql(state.get("sql") or "", deps.catalog, dialect=deps.dialect, row_limit=s.row_limit, allow_pii=s.allow_pii)
        if not g.ok:
            metrics.GUARD_BLOCKS.labels("sql", "policy").inc()
            return {"error": "Guardrail rejected the query: " + "; ".join(g.errors), "tables": g.tables}
        out: dict[str, Any] = {"sql": g.sql, "error": None, "tables": g.tables}
        if state.get("edited"):
            out |= {"approved_sql": g.sql, "edited": False}
        return out

    def approval(state: AgentState) -> dict[str, Any]:
        decision = interrupt(
            {"sql": state.get("sql"), "tables": state.get("tables"), "reasoning": (state.get("plan") or {}).get("reasoning")}
        )
        action = (decision or {}).get("action")
        trace = get_trace(state["run_id"])
        trace.spans.append(
            {
                "name": "approval",
                "kind": "human",
                "started_ms": trace._now_ms(),
                "duration_ms": 0.0,
                "status": "ok",
                "detail": {"action": action},
            }
        )
        if action == "approve":
            return {"approved_sql": state.get("sql"), "status": "running"}
        if action == "edit" and (decision.get("sql") or "").strip():
            return {"sql": decision["sql"], "edited": True, "status": "running"}
        return {"status": "rejected", "answer": _say("Okay - I did not run that query.")}

    @traced("execute")
    def execute(state: AgentState, trace: Trace) -> dict[str, Any]:
        sql = state.get("sql") or ""
        with trace.span("sql", "db") as span:
            try:
                res = run_query(sql, engine=deps.engine, row_limit=s.row_limit, timeout_s=s.query_timeout_s)
            except QueryError as e:
                span["status"] = "error"
                span["detail"]["error"] = str(e)
                return {"error": f"The database returned an error: {e}"}
            span["detail"] |= {"rows": len(res.rows), "truncated": res.truncated}
        metrics.SQL_LATENCY.observe(res.elapsed_ms / 1000)
        return {
            "error": None,
            "result": {
                "columns": res.columns,
                "rows": res.rows,
                "row_count": len(res.rows),
                "truncated": res.truncated,
                "elapsed_ms": round(res.elapsed_ms, 1),
            },
        }

    @traced("answer")
    def answer(state: AgentState, trace: Trace) -> dict[str, Any]:
        r = state.get("result") or {}
        cols: list[str] = r.get("columns", [])
        try:
            ans = deps.llm.structured(
                Answer,
                answer_messages(
                    question=state["question"],
                    sql=state.get("sql") or "",
                    columns=cols,
                    rows=r.get("rows", []),
                    truncated=r.get("truncated", False),
                ),
                step="answer",
                trace=trace,
            )
        except LLMError:
            # Degrade gracefully: the numbers are already there, only the prose is missing.
            return {"status": "done", "answer": _say(f"Here is the result ({r.get('row_count', 0)} rows).")}
        chart = ans.chart
        y = [c for c in chart.y if c in cols]
        if chart.type != "none" and (chart.x not in cols or not y or r.get("row_count", 0) < 2):
            chart = chart.model_copy(update={"type": "none"})
        return {"status": "done", "answer": ans.model_dump() | {"chart": chart.model_dump() | {"y": y}}}

    def finish(state: AgentState) -> dict[str, Any]:
        status = state.get("status") or "running"
        if status == "running":
            status = "failed" if state.get("error") else "done"
        out: dict[str, Any] = {"status": status}
        if status == "failed" and not state.get("answer"):
            out["answer"] = _say(f"I couldn't answer that: {state.get('error') or 'unknown error'}")
        text = (state.get("answer") or out.get("answer") or {}).get("answer")
        out["history"] = [Turn(question=state["question"], sql=state.get("sql") if status == "done" else None, answer=text)]
        return out

    # ---------- routing ----------
    def after_guard(state: AgentState) -> str:
        return "finish" if state.get("status") == "blocked" else "retrieve"

    def after_generate(state: AgentState) -> str:
        return "finish" if state.get("status") in ("clarify", "failed") else "check_sql"

    def can_repair(state: AgentState, reason: str) -> bool:
        if (state.get("attempts") or 0) < s.max_repair_attempts:
            metrics.REPAIRS.labels(reason).inc()
            return True
        return False

    def after_check(state: AgentState) -> str:
        if state.get("error"):
            return "generate_sql" if can_repair(state, "guard") else "finish"
        if state.get("require_approval") and state.get("approved_sql") != state.get("sql"):
            return "approval"
        return "execute"

    def after_approval(state: AgentState) -> str:
        if state.get("status") == "rejected":
            return "finish"
        return "check_sql" if state.get("edited") else "execute"

    def after_execute(state: AgentState) -> str:
        if state.get("error"):
            return "generate_sql" if can_repair(state, "database") else "finish"
        return "answer"

    g = StateGraph(AgentState)
    for name, fn in [
        ("prepare", prepare),
        ("guard_input", guard_input),
        ("retrieve", retrieve),
        ("generate_sql", generate_sql),
        ("check_sql", check),
        ("approval", approval),
        ("execute", execute),
        ("answer", answer),
        ("finish", finish),
    ]:
        g.add_node(name, fn)  # type: ignore[call-overload]
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "guard_input")
    g.add_conditional_edges("guard_input", after_guard, ["retrieve", "finish"])
    g.add_edge("retrieve", "generate_sql")
    g.add_conditional_edges("generate_sql", after_generate, ["check_sql", "finish"])
    g.add_conditional_edges("check_sql", after_check, ["generate_sql", "approval", "execute", "finish"])
    g.add_conditional_edges("approval", after_approval, ["check_sql", "execute", "finish"])
    g.add_conditional_edges("execute", after_execute, ["generate_sql", "answer", "finish"])
    g.add_edge("answer", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)
