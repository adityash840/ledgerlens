"""One interface for typed LLM calls, whatever the provider.

Real providers go through LangChain (`init_chat_model`), so Gemini and Claude are a config switch:
    LLM_PROVIDER=google_genai LLM_MODEL=gemini-3.8-flash
    LLM_PROVIDER=anthropic    LLM_MODEL=claude-haiku-5-5
Every call is rate-limited, retried on transient errors, validated against a Pydantic schema and traced.
`fake` is a deterministic offline model for tests, CI and a no-key demo.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol, TypeVar

import structlog
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from app.config import get_settings
from app.observability.tracing import Trace

T = TypeVar("T", bound=BaseModel)
log = structlog.get_logger(__name__)


class LLMError(Exception):
    """The model could not produce a valid answer (after retries)."""


class StructuredLLM(Protocol):
    model_name: str

    def structured(self, schema: type[T], messages: list[BaseMessage], *, step: str, trace: Trace | None = None) -> T: ...


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


def _record(trace: Trace | None, step: str, model: str, started: float, usage: Usage, ok: bool, error: str | None = None) -> None:
    if trace is None:
        return
    trace.record_llm(
        step=step,
        model=model,
        started_ms=round((started - trace.t0) * 1000, 2),
        duration_ms=(time.perf_counter() - started) * 1000,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        ok=ok,
        error=error,
    )


class LangChainLLM:
    def __init__(self, provider: str, model: str) -> None:
        from langchain.chat_models import init_chat_model
        from langchain_core.rate_limiters import InMemoryRateLimiter

        s = get_settings()
        limiter = InMemoryRateLimiter(
            requests_per_second=s.llm_requests_per_minute / 60, check_every_n_seconds=0.1, max_bucket_size=2
        )
        kwargs: dict[str, Any] = {"temperature": s.llm_temperature, "rate_limiter": limiter, "max_retries": s.llm_max_retries}
        key = s.google_api_key if provider == "google_genai" else s.anthropic_api_key
        if key:
            kwargs["api_key"] = key
        if provider == "anthropic":
            kwargs["max_tokens"] = 4096
        self.model_name = model
        self.chat = init_chat_model(model, model_provider=provider, **kwargs)

    def structured(self, schema: type[T], messages: list[BaseMessage], *, step: str, trace: Trace | None = None) -> T:
        runnable = self.chat.with_structured_output(schema, include_raw=True)
        usage = Usage()
        last_error = "no output"
        for _attempt in range(2):  # one extra try when the output doesn't match the schema
            started = time.perf_counter()
            try:
                out = runnable.invoke(messages, config={"run_name": f"ledgerlens.{step}", "tags": ["ledgerlens", step]})
            except Exception as e:
                _record(trace, step, self.model_name, started, usage, False, str(e)[:200])
                raise LLMError(f"{type(e).__name__}: {str(e)[:300]}") from e
            raw = out.get("raw") if isinstance(out, dict) else None
            meta = getattr(raw, "usage_metadata", None) or {}
            usage = Usage(int(meta.get("input_tokens", 0)), int(meta.get("output_tokens", 0)))
            parsed = out.get("parsed") if isinstance(out, dict) else out
            if isinstance(parsed, schema):
                _record(trace, step, self.model_name, started, usage, True)
                return parsed
            last_error = str(out.get("parsing_error") if isinstance(out, dict) else "unparseable")[:200]
            _record(trace, step, self.model_name, started, usage, False, f"invalid structured output: {last_error}")
        raise LLMError(f"model returned output that does not match {schema.__name__}: {last_error}")


Responder = Callable[[type[BaseModel], list[BaseMessage], str], BaseModel]


class FakeLLM:
    """Deterministic stand-in. By default it answers with the closest retrieved example's SQL, which makes an
    offline demo work for questions near the examples. Tests pass a custom `responder` or a list of `responses`."""

    model_name = "fake"

    def __init__(self, responder: Responder | None = None, responses: list[BaseModel] | None = None) -> None:
        self.responder = responder
        self.responses = list(responses or [])
        self.calls: list[tuple[str, list[BaseMessage]]] = []

    def structured(self, schema: type[T], messages: list[BaseMessage], *, step: str, trace: Trace | None = None) -> T:
        started = time.perf_counter()
        self.calls.append((step, messages))
        if self.responses:
            out = self.responses.pop(0)
        elif self.responder:
            out = self.responder(schema, messages, step)
        else:
            out = default_fake_response(schema, messages)
        prompt_chars = sum(len(str(m.content)) for m in messages)
        _record(trace, step, self.model_name, started, Usage(prompt_chars // 4, len(out.model_dump_json()) // 4), True)
        if not isinstance(out, schema):
            raise LLMError(f"fake response is {type(out).__name__}, expected {schema.__name__}")
        return out


def default_fake_response(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
    from app.llm.schemas import Answer, ChartSpec, SQLPlan

    text = str(messages[-1].content)
    if schema is SQLPlan:
        m = re.search(r"<examples>\s*Q: .*?\nSQL:\n(.*?)(?:\n\nQ: |\n</examples>)", text, re.S)
        sql = m.group(1).strip() if m else "SELECT COUNT(*) AS orders FROM sales_orders"
        return SQLPlan(
            reasoning="Offline demo model: reusing the closest verified example query.",
            sql=sql,
            assumptions=["Offline demo mode: answers come from the nearest example, not a real LLM."],
        )
    if schema is Answer:
        cols = re.search(r'columns="([^"]*)"', text)
        n = re.search(r'row_count="(\d+)"', text)
        names = cols.group(1).split(", ") if cols else []
        chart = (
            ChartSpec(type="bar", x=names[0], y=names[1:2])
            if len(names) >= 2 and int(n.group(1) if n else 0) > 1
            else ChartSpec(type="none")
        )
        return Answer(
            answer=f"The query returned {n.group(1) if n else 0} row(s). (Offline demo mode - set an API key for written answers.)",
            chart=chart,
            follow_ups=[],
        )
    raise LLMError(f"no fake response for {schema.__name__}")


@lru_cache
def get_llm() -> StructuredLLM:
    s = get_settings()
    if s.llm_provider == "fake":
        return FakeLLM()
    env_key = "GOOGLE_API_KEY" if s.llm_provider == "google_genai" else "ANTHROPIC_API_KEY"
    key = s.google_api_key if s.llm_provider == "google_genai" else s.anthropic_api_key
    if not (key or os.environ.get(env_key)):
        log.warning("llm.no_api_key", provider=s.llm_provider, using="fake", fix=f"set {env_key} in .env")
        return FakeLLM()
    return LangChainLLM(s.llm_provider, s.llm_model)
