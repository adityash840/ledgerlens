import json

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import get_settings


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def sse_events(text: str) -> list[dict]:
    return [json.loads(line[5:].strip()) for line in text.splitlines() if line.startswith("data:")]


def test_health_ready_metrics(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["warehouse"] is True
    assert "ledgerlens_runs_total" in client.get("/metrics").text


def test_ask_streams_steps_and_final(client):
    r = client.post("/api/ask", json={"question": "Number of orders by sales channel in Q3 2025"})
    assert r.status_code == 200
    events = sse_events(r.text)
    final = next(e["data"] for e in events if e["type"] == "final")
    assert final["status"] == "done" and final["row_count"] == 3
    run = client.get(f"/api/runs/{final['run_id']}").json()
    assert run["spans"] and run["question"].startswith("Number of orders")
    assert client.post(f"/api/runs/{final['run_id']}/feedback", json={"rating": 1}).json() == {"ok": True}
    stats = client.get("/api/runs").json()["stats"]
    assert stats["runs"] >= 1 and stats["thumbs_up"] >= 1


def test_validation_errors(client):
    assert client.post("/api/ask", json={"question": ""}).status_code == 422
    assert client.post("/api/ask", json={"question": "x", "thread_id": "../../etc"}).status_code == 422
    assert client.post("/api/runs/nope/feedback", json={"rating": 1}).status_code == 404


def test_schema_marks_pii(client):
    tables = {t["name"]: t for t in client.get("/api/schema").json()["tables"]}
    pii = {c["name"] for c in tables["customers"]["columns"] if c["pii"]}
    assert pii == {"email", "phone"}


def test_api_key_enforced_when_set(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", "s3cret")
    assert client.get("/api/config").status_code == 401
    assert client.get("/api/config", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/health").status_code == 200
