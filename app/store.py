"""The app's own store (SQLite): run traces, spans and user feedback. Separate from the read-only warehouse."""

from __future__ import annotations

import json
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import get_settings

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  thread_id TEXT,
  created_at TEXT NOT NULL,
  question TEXT NOT NULL,
  status TEXT NOT NULL,
  sql TEXT,
  error TEXT,
  model TEXT,
  prompt_version TEXT,
  attempts INTEGER DEFAULT 0,
  row_count INTEGER,
  total_ms REAL,
  input_tokens INTEGER DEFAULT 0,
  output_tokens INTEGER DEFAULT 0,
  cost_usd REAL DEFAULT 0,
  tables TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs (created_at DESC);
CREATE TABLE IF NOT EXISTS spans (
  run_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  started_ms REAL NOT NULL,
  duration_ms REAL NOT NULL,
  status TEXT NOT NULL,
  model TEXT,
  input_tokens INTEGER,
  output_tokens INTEGER,
  cost_usd REAL,
  detail TEXT,
  PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS feedback (
  run_id TEXT PRIMARY KEY,
  rating INTEGER NOT NULL,
  comment TEXT,
  created_at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)

    def save_run(self, run: dict[str, Any], spans: list[dict[str, Any]]) -> None:
        cols = [
            "run_id",
            "thread_id",
            "created_at",
            "question",
            "status",
            "sql",
            "error",
            "model",
            "prompt_version",
            "attempts",
            "row_count",
            "total_ms",
            "input_tokens",
            "output_tokens",
            "cost_usd",
            "tables",
        ]
        values = [json.dumps(run[c]) if c == "tables" else run.get(c) for c in cols]
        with self.lock, self.conn:
            self.conn.execute(
                f"INSERT INTO runs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
                f"ON CONFLICT(run_id) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in cols[1:] if c != 'created_at')}",
                values,
            )
            self.conn.execute("DELETE FROM spans WHERE run_id = ?", (run["run_id"],))
            self.conn.executemany(
                "INSERT INTO spans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run["run_id"],
                        i,
                        s["name"],
                        s["kind"],
                        s["started_ms"],
                        s["duration_ms"],
                        s["status"],
                        s.get("model"),
                        s.get("input_tokens"),
                        s.get("output_tokens"),
                        s.get("cost_usd"),
                        json.dumps(s.get("detail") or {}),
                    )
                    for i, s in enumerate(spans)
                ],
            )

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT r.*, f.rating FROM runs r LEFT JOIN feedback f USING (run_id) ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._run(r) for r in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.lock:
            r = self.conn.execute(
                "SELECT r.*, f.rating, f.comment FROM runs r LEFT JOIN feedback f USING (run_id) WHERE run_id = ?", (run_id,)
            ).fetchone()
            spans = self.conn.execute("SELECT * FROM spans WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
        if not r:
            return None
        out = self._run(r)
        out["spans"] = [{**dict(s), "detail": json.loads(s["detail"] or "{}")} for s in spans]
        return out

    def stats(self) -> dict[str, Any]:
        with self.lock:
            row = self.conn.execute("""
              SELECT COUNT(*) AS runs, AVG(total_ms) AS avg_ms, SUM(cost_usd) AS cost_usd,
                     SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
                     AVG(CASE WHEN status = 'done' THEN 1.0 ELSE 0 END) AS success_rate,
                     AVG(CASE WHEN attempts > 1 THEN 1.0 ELSE 0 END) AS repair_rate
              FROM runs""").fetchone()
            fb = self.conn.execute("SELECT SUM(rating > 0) AS up, SUM(rating < 0) AS down FROM feedback").fetchone()
            lat = [
                r[0]
                for r in self.conn.execute("SELECT total_ms FROM runs WHERE total_ms IS NOT NULL ORDER BY total_ms").fetchall()
            ]
        p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else None
        return {**dict(row), "p95_ms": p95, "thumbs_up": fb["up"] or 0, "thumbs_down": fb["down"] or 0}

    def add_feedback(self, run_id: str, rating: int, comment: str | None, at: str) -> bool:
        with self.lock, self.conn:
            if not self.conn.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone():
                return False
            self.conn.execute(
                "INSERT INTO feedback VALUES (?, ?, ?, ?) ON CONFLICT(run_id) DO UPDATE SET rating = excluded.rating, comment = excluded.comment, created_at = excluded.created_at",
                (run_id, rating, comment, at),
            )
        return True

    @staticmethod
    def _run(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["tables"] = json.loads(d.get("tables") or "[]")
        return d


@lru_cache
def get_store() -> Store:
    return Store(get_settings().app_db_path)
