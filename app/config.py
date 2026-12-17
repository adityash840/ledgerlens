"""Typed settings, read from the environment and an optional .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # ---- data ----
    # The warehouse the agent queries. SQLite by default; any SQLAlchemy URL works (postgresql+psycopg://...).
    warehouse_url: str = f"sqlite:///{ROOT / 'data' / 'erp.db'}"
    # Where conversation checkpoints and traces are kept.
    app_db_path: Path = ROOT / "data" / "app.db"

    # ---- LLM ----
    llm_provider: Literal["google_genai", "anthropic", "fake"] = "google_genai"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_temperature: float = 0.0
    llm_requests_per_minute: float = 10.0
    llm_max_retries: int = 3
    google_api_key: str | None = None
    anthropic_api_key: str | None = None

    # ---- retrieval ----
    embeddings_backend: Literal["fastembed", "hash"] = "fastembed"
    embeddings_model: str = "BAAI/bge-small-en-v1.5"
    retrieval_top_tables: int = 6
    retrieval_top_examples: int = 3

    # ---- agent / guardrails ----
    max_repair_attempts: int = 3
    require_approval: bool = False
    row_limit: int = 500
    query_timeout_s: float = 15.0
    allow_pii: bool = False
    max_question_chars: int = 1000

    # ---- API ----
    api_key: str | None = Field(default=None, description="If set, /api/* requires the X-API-Key header.")
    cors_origins: list[str] = ["http://localhost:5173"]
    rate_limit_per_minute: int = 30
    log_level: str = "INFO"
    log_json: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
