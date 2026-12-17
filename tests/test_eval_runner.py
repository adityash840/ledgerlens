"""The eval runner: provider problems must never be scored as wrong answers."""

from app.evals import run as eval_run
from app.evals.run import eval_agent, load_cases
from app.llm.providers import FakeLLM, LLMError
from app.llm.schemas import Answer, ChartSpec, SQLPlan


def test_quota_error_stops_the_run_and_marks_it_incomplete(make_service):
    calls = {"n": 0}

    def responder(schema, msgs, step):
        calls["n"] += 1
        raise LLMError("GoogleRateLimitError: 429 RESOURCE_EXHAUSTED. You exceeded your current quota")

    cases = [c for c in load_cases() if c.get("sql")][:5]
    report = eval_agent(cases, service=make_service(FakeLLM(responder=responder)))
    assert report["incomplete"] == 5
    assert report["cases"] == []
    assert calls["n"] == 1  # stopped after the first refusal


def test_transient_outage_is_retried_not_scored(make_service, monkeypatch):
    monkeypatch.setattr(eval_run, "TRANSIENT_PAUSE_S", 0)
    state = {"failed_once": False}

    def responder(schema, msgs, step):
        if not state["failed_once"]:
            state["failed_once"] = True
            raise LLMError("GoogleAPIError: 503 UNAVAILABLE. This model is currently experiencing high demand")
        if schema is SQLPlan:
            return SQLPlan(reasoning="ok", sql="SELECT COUNT(*) FROM customers")
        return Answer(answer="x", chart=ChartSpec(type="none"))

    cases = [c for c in load_cases() if c["id"] == "e01"]
    report = eval_agent(cases, service=make_service(FakeLLM(responder=responder)))
    assert report["incomplete"] == 0
    assert report["execution_accuracy"] == 1.0


def test_real_wrong_answers_still_count(make_service):
    def responder(schema, msgs, step):
        if schema is SQLPlan:
            return SQLPlan(reasoning="wrong on purpose", sql="SELECT 1 AS n")
        return Answer(answer="x", chart=ChartSpec(type="none"))

    cases = [c for c in load_cases() if c["id"] in ("e01", "e07")]
    report = eval_agent(cases, service=make_service(FakeLLM(responder=responder)))
    assert report["incomplete"] == 0
    assert report["execution_accuracy"] == 0.0 and len(report["cases"]) == 2
