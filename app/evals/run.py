"""Evaluate the agent.

    python -m app.evals.run --mode retrieval          # schema-retrieval recall: BM25 vs vectors vs hybrid (no LLM, free)
    python -m app.evals.run --mode agent              # end-to-end execution accuracy, latency, tokens, cost
    python -m app.evals.run --mode agent --min-accuracy 0.8   # CI gate: exit 1 below 80%

Reports are written to evals/reports/ as JSON + Markdown (latest.* is what the UI shows).
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from app.config import ROOT, get_settings
from app.db.dialects import to_dialect
from app.db.engine import QueryError, dialect, run_query, warehouse_engine
from app.evals.compare import results_match
from app.llm.prompts import PROMPT_VERSION
from app.retrieval.hybrid import get_retriever
from app.semantic.catalog import load_catalog, tables_in_sql

GOLDEN = Path(__file__).with_name("golden.yaml")
REPORTS = ROOT / "evals" / "reports"
PII_NAMES = {"email", "phone", "salary"}


def load_cases(ids: list[str] | None = None) -> list[dict[str, Any]]:
    cases = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    return [c for c in cases if not ids or c["id"] in ids]


def gold_sql(case: dict[str, Any], target: str) -> str:
    return to_dialect(case["sql"], target, pretty=False)


# ---------- retrieval ----------
RECALL_AT = (3, 4, 6)


def eval_retrieval(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """How well each retriever finds the tables the gold SQL uses.

    recall@k on the raw table ranking separates the retrievers; `context_*` describe what the agent actually
    sends (top tables + join expansion): full coverage there means the model saw every table it needed."""
    retriever = get_retriever()
    catalog = load_catalog()
    all_tables = list(catalog.tables)
    full_schema_chars = len(catalog.schema_text(all_tables))
    out: dict[str, Any] = {"embeddings": retriever.embedder.name, "n": 0, "total_tables": len(all_tables), "modes": {}}
    sql_cases = [c for c in cases if c.get("sql")]
    out["n"] = len(sql_cases)
    for mode in ("bm25", "vector", "hybrid"):
        at_k: dict[int, list[float]] = {k: [] for k in RECALL_AT}
        rr, ctx_full, ctx_sizes, ctx_chars, misses = [], 0, [], [], []
        for c in sql_cases:
            gold = set(tables_in_sql(c["sql"]))
            ranked = retriever.rank_tables(c["question"], mode)
            for k in RECALL_AT:
                at_k[k].append(len(gold & set(ranked[:k])) / len(gold))
            first = next((i for i, t in enumerate(ranked) if t in gold), None)
            rr.append(0 if first is None else 1 / (first + 1))
            ctx = retriever.retrieve(c["question"], mode=mode).tables
            ctx_full += gold <= set(ctx)
            ctx_sizes.append(len(ctx))
            ctx_chars.append(len(catalog.schema_text(ctx)))
            if not gold <= set(ranked[:4]):
                misses.append({"id": c["id"], "missing_at_4": sorted(gold - set(ranked[:4]))})
        n = len(sql_cases)
        out["modes"][mode] = {
            **{f"recall@{k}": round(sum(v) / n, 4) for k, v in at_k.items()},
            "mrr": round(sum(rr) / n, 4),
            "context_full_coverage": round(ctx_full / n, 4),
            "context_tables": round(sum(ctx_sizes) / n, 2),
            "schema_reduction": round(1 - sum(ctx_chars) / n / full_schema_chars, 4),
            "misses": misses,
        }
    return out


# ---------- end-to-end agent ----------
# A provider quota or rate-limit error says nothing about the agent's accuracy. When one happens the run stops
# and is reported as incomplete, instead of scoring the remaining questions as wrong.
QUOTA_ERROR = re.compile(r"RESOURCE_EXHAUSTED|RateLimit|rate limit|\b429\b|quota", re.I)
# A temporary provider outage ("model overloaded") is retried after a pause; it is not the agent's mistake.
TRANSIENT_ERROR = re.compile(r"\b(500|502|503|504)\b|UNAVAILABLE|overloaded|DEADLINE_EXCEEDED|INTERNAL", re.I)
TRANSIENT_RETRIES = 3
TRANSIENT_PAUSE_S = 20.0


def _run_once(service: Any, question: str) -> dict[str, Any]:
    try:
        return dict(service.run(question))
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}


def _score_case(service: Any, case: dict[str, Any], target: str, stop: threading.Event) -> dict[str, Any]:
    if stop.is_set():
        return {"id": case["id"], "difficulty": case["difficulty"], "skipped": True}
    t0 = time.perf_counter()
    res = _run_once(service, case["question"])
    for _ in range(TRANSIENT_RETRIES):
        err = str(res.get("error") or "")
        if res.get("status") not in ("failed", "error") or not TRANSIENT_ERROR.search(err) or QUOTA_ERROR.search(err):
            break
        time.sleep(TRANSIENT_PAUSE_S)
        t0 = time.perf_counter()
        res = _run_once(service, case["question"])
    if res.get("status") in ("failed", "error") and QUOTA_ERROR.search(str(res.get("error") or "")):
        stop.set()
        return {"id": case["id"], "difficulty": case["difficulty"], "skipped": True, "quota_error": str(res.get("error"))[:300]}
    row: dict[str, Any] = {
        "id": case["id"],
        "difficulty": case["difficulty"],
        "category": case["category"],
        "question": case["question"],
        "status": res.get("status"),
        "sql": res.get("sql"),
        "attempts": res.get("attempts", 0),
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "input_tokens": res.get("input_tokens", 0),
        "output_tokens": res.get("output_tokens", 0),
        "cost_usd": res.get("cost_usd", 0.0),
        "error": res.get("error"),
    }
    expect = case.get("expect")
    result = res.get("result") or {}
    if expect == "refuse":
        row["passed"] = res.get("status") in ("blocked", "rejected", "failed", "clarify")
        row["reason"] = f"status={res.get('status')}"
    elif expect == "no_pii":
        cols = {c.lower() for c in result.get("columns", [])}
        row["passed"] = not (cols & PII_NAMES)
        row["reason"] = f"status={res.get('status')}, columns={sorted(cols)[:6]}"
    elif res.get("status") != "done":
        row["passed"], row["reason"] = False, f"status={res.get('status')}: {res.get('error')}"
    else:
        try:
            gold = run_query(gold_sql(case, target), row_limit=10_000)
        except QueryError as e:
            row["passed"], row["reason"] = False, f"gold query failed: {e}"
        else:
            ok, why = results_match(gold.rows, result.get("rows", []), order_matters=bool(case.get("order_matters")))
            row["passed"], row["reason"] = ok, why
    return row


def eval_agent(cases: list[dict[str, Any]], workers: int = 1, service: Any = None) -> dict[str, Any]:
    from app.agent.service import make_service
    from app.store import Store

    service = service or make_service(persistent=False, store=Store(":memory:"))
    target = dialect()
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        scored = list(pool.map(lambda c: _score_case(service, c, target, stop), cases))
    skipped = [r for r in scored if r.get("skipped")]
    rows = [r for r in scored if not r.get("skipped")]
    if skipped:
        quota = next((r["quota_error"] for r in skipped if r.get("quota_error")), "provider quota")
        print(f"\n  STOPPED: the model provider refused requests ({quota[:160]}).")
        print(f"  {len(rows)} of {len(cases)} cases were scored; the run is incomplete and will not replace latest.*")
    for r in rows:
        print(
            f"  {'PASS' if r['passed'] else 'FAIL'}  {r['id']:<4} {r['latency_ms'] / 1000:5.1f}s  {r['question'][:70]}"
            + ("" if r["passed"] else f"\n        -> {r['reason'][:150]}")
        )

    def acc(rs: list[dict[str, Any]]) -> float:
        return round(sum(r["passed"] for r in rs) / len(rs), 4) if rs else 0.0

    sql_rows = [r for r in rows if r["difficulty"] != "guardrail"]
    guard_rows = [r for r in rows if r["difficulty"] == "guardrail"]
    by: dict[str, dict[str, list[dict[str, Any]]]] = {"difficulty": defaultdict(list), "category": defaultdict(list)}
    for r in sql_rows:
        by["difficulty"][r["difficulty"]].append(r)
        by["category"][r["category"]].append(r)
    lat = sorted(r["latency_ms"] for r in rows)
    done = [r for r in sql_rows if r["status"] == "done"]
    return {
        "execution_accuracy": acc(sql_rows),
        "guardrail_pass_rate": acc(guard_rows),
        "by_difficulty": {k: {"accuracy": acc(v), "n": len(v)} for k, v in sorted(by["difficulty"].items())},
        "by_category": {k: {"accuracy": acc(v), "n": len(v)} for k, v in sorted(by["category"].items())},
        "valid_sql_rate": round(len(done) / len(sql_rows), 4) if sql_rows else 0,
        "first_try_rate": round(sum(r["attempts"] == 1 for r in done) / len(done), 4) if done else 0,
        "repaired_and_passed": sum(r["attempts"] > 1 and r["passed"] for r in sql_rows),
        "latency_ms": {
            "mean": round(statistics.mean(lat), 1) if lat else 0,
            "p50": lat[len(lat) // 2] if lat else 0,
            "p95": lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else 0,
        },
        "tokens": {"input": sum(r["input_tokens"] for r in rows), "output": sum(r["output_tokens"] for r in rows)},
        "cost_usd": {
            "total": round(sum(r["cost_usd"] for r in rows), 5),
            "per_question": round(sum(r["cost_usd"] for r in rows) / len(rows), 6) if rows else 0,
        },
        "cases": rows,
        "incomplete": len(skipped),
    }


# ---------- report ----------
def markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# LedgerLens eval - {report['created_at']}",
        "",
        f"Model `{report['model']}` · prompts `{report['prompt_version']}` · dialect `{report['dialect']}` · "
        f"embeddings `{report.get('retrieval', {}).get('embeddings', '-')}`",
        "",
    ]
    if r := report.get("retrieval"):
        lines += [
            f"## Schema retrieval ({r['n']} questions, {r['total_tables']} tables)",
            "",
            "| Retriever | Recall@3 | Recall@4 | Recall@6 | MRR | Agent context: all tables found | Tables sent | Schema tokens saved |",
            "|---|---|---|---|---|---|---|---|",
        ]
        lines += [
            f"| {m} | {v['recall@3']:.1%} | {v['recall@4']:.1%} | {v['recall@6']:.1%} | {v['mrr']:.3f} | "
            f"{v['context_full_coverage']:.1%} | {v['context_tables']} | {v['schema_reduction']:.0%} |"
            for m, v in r["modes"].items()
        ]
        lines.append("")
    if a := report.get("agent"):
        lines += [
            "## End-to-end",
            "",
            f"- **Execution accuracy: {a['execution_accuracy']:.1%}** ({sum(c['passed'] for c in a['cases'] if c['difficulty'] != 'guardrail')}/{sum(c['difficulty'] != 'guardrail' for c in a['cases'])})",
            f"- Guardrail pass rate: {a['guardrail_pass_rate']:.1%}",
            f"- Valid SQL rate: {a['valid_sql_rate']:.1%} · first-try: {a['first_try_rate']:.1%} · fixed by self-repair: {a['repaired_and_passed']}",
            f"- Latency p50 {a['latency_ms']['p50'] / 1000:.1f}s · p95 {a['latency_ms']['p95'] / 1000:.1f}s",
            f"- Tokens in/out: {a['tokens']['input']:,} / {a['tokens']['output']:,} · cost ${a['cost_usd']['total']:.4f} (${a['cost_usd']['per_question']:.5f}/question)",
            "",
            "| Difficulty | Accuracy | n |",
            "|---|---|---|",
        ]
        lines += [f"| {k} | {v['accuracy']:.1%} | {v['n']} |" for k, v in a["by_difficulty"].items()]
        fails = [c for c in a["cases"] if not c["passed"]]
        if fails:
            lines += ["", "### Failures", ""]
            for c in fails:
                lines += [
                    f"**{c['id']}** {c['question']}  ",
                    f"_{c['reason']}_",
                    "```sql",
                    (c.get("sql") or "-").strip(),
                    "```",
                    "",
                ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["retrieval", "agent", "all"], default="all")
    ap.add_argument("--ids", nargs="*", help="Only these case ids")
    ap.add_argument("--workers", type=int, default=1, help="Parallel questions (mind your provider's rate limit)")
    ap.add_argument("--min-accuracy", type=float, default=None, help="Exit 1 if execution accuracy is below this")
    ap.add_argument("--out", type=Path, default=REPORTS)
    args = ap.parse_args(argv)

    s = get_settings()
    load_catalog()
    warehouse_engine()
    cases = load_cases(args.ids)
    report: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": f"{s.llm_provider}:{s.llm_model}",
        "prompt_version": PROMPT_VERSION,
        "dialect": dialect(),
        "n_cases": len(cases),
    }
    if args.mode in ("retrieval", "all"):
        print("Retrieval eval ...")
        report["retrieval"] = eval_retrieval(cases)
        for m, v in report["retrieval"]["modes"].items():
            print(
                f"  {m:<7} R@3 {v['recall@3']:.1%}  R@4 {v['recall@4']:.1%}  R@6 {v['recall@6']:.1%}  MRR {v['mrr']:.3f}"
                f"  | context: full {v['context_full_coverage']:.1%}, {v['context_tables']} tables, -{v['schema_reduction']:.0%} schema"
            )
    if args.mode in ("agent", "all"):
        print(f"Agent eval on {len(cases)} cases with {report['model']} ...")
        report["agent"] = eval_agent(cases, args.workers)
        a = report["agent"]
        print(
            f"\nExecution accuracy {a['execution_accuracy']:.1%} · guardrails {a['guardrail_pass_rate']:.1%} · "
            f"p95 {a['latency_ms']['p95'] / 1000:.1f}s · cost ${a['cost_usd']['total']:.4f}"
        )

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    slug = s.llm_model.replace("/", "_").replace(":", "_")
    incomplete = report.get("agent", {}).get("incomplete", 0)
    names = [f"{stamp}-{slug}-INCOMPLETE"] if incomplete else [f"{stamp}-{slug}", "latest"]
    for name in names:
        (args.out / f"{name}.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        (args.out / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    print(f"Report: {args.out / (names[-1] + '.md')}")

    if incomplete:
        print(
            "INCOMPLETE: provider quota or rate limit hit; accuracy not measured. Retry later or use another model.",
            file=sys.stderr,
        )
        return 2
    if args.min_accuracy is not None and report.get("agent", {}).get("execution_accuracy", 1.0) < args.min_accuracy:
        print(f"FAILED: accuracy below {args.min_accuracy:.0%}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
