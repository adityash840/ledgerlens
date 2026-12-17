"""HTTP API. Answers stream as Server-Sent Events so the UI can show each step as it happens."""

from __future__ import annotations

import json
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import structlog
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.agent.service import get_service
from app.config import ROOT, get_settings
from app.db.engine import dialect, live_tables, ping
from app.llm.prompts import PROMPT_VERSION
from app.logging_setup import configure_logging
from app.retrieval.hybrid import get_retriever
from app.semantic.catalog import load_catalog
from app.store import get_store

log = structlog.get_logger("ledgerlens.api")
WEB_DIST = ROOT / "web" / "dist"
REPORTS = ROOT / "evals" / "reports"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    if s.warehouse_url.startswith("sqlite:///") and not Path(s.warehouse_url.removeprefix("sqlite:///")).exists():
        from app.db.seed import seed

        log.info("warehouse.seeding", url=s.warehouse_url)
        seed(s.warehouse_url)
    missing = set(load_catalog().tables) - live_tables()
    if missing:
        log.warning("catalog.tables_missing_in_warehouse", tables=sorted(missing))
    get_retriever()  # load the embedding model and index before the first request
    get_service()
    log.info("startup.ready", provider=s.llm_provider, model=s.llm_model, dialect=dialect(), prompt_version=PROMPT_VERSION)
    yield


app = FastAPI(
    title="LedgerLens",
    version="1.0.0",
    lifespan=lifespan,
    description="Ask questions about ERP data in plain English. Text-to-SQL agent with guardrails, traces and evals.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def request_context(request: Request, call_next: Any) -> Response:
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    structlog.contextvars.bind_contextvars(request_id=rid)
    t0 = time.perf_counter()
    response: Response = await call_next(request)
    response.headers["x-request-id"] = rid
    response.headers["x-content-type-options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        log.info(
            "http.request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            ms=round((time.perf_counter() - t0) * 1000, 1),
        )
    structlog.contextvars.clear_contextvars()
    return response


# ---------- auth & rate limiting ----------
def require_api_key(request: Request) -> None:
    key = get_settings().api_key
    if key and not secrets.compare_digest(request.headers.get("x-api-key", ""), key):
        raise HTTPException(401, "Missing or invalid X-API-Key header")


class RateLimiter:
    """Sliding one-minute window per client. In-process; put a shared limiter (e.g. Redis) in front when scaling out."""

    def __init__(self) -> None:
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def __call__(self, request: Request) -> None:
        limit = get_settings().rate_limit_per_minute
        who = request.headers.get("x-api-key") or (request.client.host if request.client else "anon")
        now = time.monotonic()
        with self.lock:
            q = self.hits[who]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(429, f"Rate limit: {limit} questions per minute", headers={"Retry-After": "60"})
            q.append(now)


rate_limit = RateLimiter()
protected = [Depends(require_api_key)]


# ---------- models ----------
class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    require_approval: bool | None = None


class ResumeRequest(BaseModel):
    action: Literal["approve", "edit", "reject"]
    sql: str | None = Field(default=None, max_length=20_000)


class FeedbackRequest(BaseModel):
    rating: Literal[1, -1]
    comment: str | None = Field(default=None, max_length=2000)


def _sse(events: Iterator[dict[str, Any]]) -> Iterator[dict[str, str]]:
    for e in events:
        yield {"event": e["type"], "data": json.dumps(e, default=str)}


# ---------- routes ----------
@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", tags=["ops"])
def ready() -> JSONResponse:
    ok = ping()
    return JSONResponse({"status": "ready" if ok else "warehouse unavailable", "warehouse": ok}, status_code=200 if ok else 503)


@app.get("/metrics", tags=["ops"])
def prometheus_metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/ask", tags=["agent"], dependencies=[*protected, Depends(rate_limit)])
def ask(body: AskRequest) -> EventSourceResponse:
    return EventSourceResponse(_sse(get_service().ask(body.question, body.thread_id, body.require_approval)))


@app.post("/api/threads/{thread_id}/resume", tags=["agent"], dependencies=[*protected, Depends(rate_limit)])
def resume(thread_id: str, body: ResumeRequest) -> EventSourceResponse:
    return EventSourceResponse(_sse(get_service().resume(thread_id, body.model_dump())))


@app.get("/api/config", tags=["meta"], dependencies=protected)
def config() -> dict[str, Any]:
    s = get_settings()
    r = get_retriever()
    return {
        "provider": s.llm_provider,
        "model": get_service().deps.llm.model_name,
        "dialect": dialect(),
        "prompt_version": PROMPT_VERSION,
        "embeddings": r.embedder.name,
        "require_approval": s.require_approval,
        "row_limit": s.row_limit,
        "max_repair_attempts": s.max_repair_attempts,
        "auth": bool(s.api_key),
    }


@app.get("/api/schema", tags=["meta"], dependencies=protected)
def schema() -> dict[str, Any]:
    c = load_catalog()
    return {
        "tables": [
            {
                "name": t.name,
                "description": t.description,
                "columns": [{"name": col.name, "description": col.description, "pii": col.pii} for col in t.columns],
            }
            for t in c.tables.values()
        ],
        "metrics": [{"name": m.name, "definition": m.definition, "synonyms": list(m.synonyms)} for m in c.metrics.values()],
    }


@app.get("/api/suggestions", tags=["meta"], dependencies=protected)
def suggestions() -> list[str]:
    return [
        "Which product categories grew fastest in 2025 compared to 2024?",
        "How did revenue during Diwali season 2025 compare with 2024?",
        "Who are our top 10 customers by revenue, and which region are they in?",
        "Which customers have the most overdue receivables?",
        "Which suppliers deliver late most often?",
        "What is our gross margin % by sales channel?",
    ]


@app.get("/api/runs", tags=["observability"], dependencies=protected)
def runs(limit: int = 50) -> dict[str, Any]:
    store = get_store()
    return {"runs": store.list_runs(min(max(limit, 1), 200)), "stats": store.stats()}


@app.get("/api/runs/{run_id}", tags=["observability"], dependencies=protected)
def run_detail(run_id: str) -> dict[str, Any]:
    r = get_store().get_run(run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    return r


@app.post("/api/runs/{run_id}/feedback", tags=["observability"], dependencies=protected)
def feedback(run_id: str, body: FeedbackRequest) -> dict[str, bool]:
    if not get_store().add_feedback(run_id, body.rating, body.comment, datetime.now(UTC).isoformat(timespec="seconds")):
        raise HTTPException(404, "Run not found")
    return {"ok": True}


@app.get("/api/evals/latest", tags=["evals"], dependencies=protected)
def latest_eval() -> Any:
    path = REPORTS / "latest.json"
    if not path.exists():
        raise HTTPException(404, "No eval report yet. Run: python -m app.evals.run")
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- the web UI (built by `npm run build` in web/) ----------
if WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        file = (WEB_DIST / path).resolve()
        if path and file.is_file() and WEB_DIST.resolve() in file.parents:
            return FileResponse(file)
        return FileResponse(WEB_DIST / "index.html")
