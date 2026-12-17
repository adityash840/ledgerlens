"""Tests run fully offline: a seeded SQLite warehouse, hash embeddings and a scripted fake LLM."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.agent import service as service_mod
from app.config import get_settings
from app.db import engine as engine_mod
from app.llm import providers
from app.retrieval import embeddings, hybrid
from app.store import Store, get_store


def _clear_caches() -> None:
    for f in (
        get_settings,
        engine_mod.warehouse_engine,
        embeddings.get_embedder,
        hybrid.get_retriever,
        providers.get_llm,
        get_store,
        service_mod.get_service,
    ):
        f.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    tmp = tmp_path_factory.mktemp("ledgerlens")
    db = tmp / "erp.db"
    os.environ.update(
        {
            "WAREHOUSE_URL": f"sqlite:///{db.as_posix()}",
            "APP_DB_PATH": str(tmp / "app.db"),
            "LLM_PROVIDER": "fake",
            "EMBEDDINGS_BACKEND": "hash",
            "REQUIRE_APPROVAL": "false",
            "RATE_LIMIT_PER_MINUTE": "1000",
        }
    )
    os.environ.pop("API_KEY", None)
    _clear_caches()
    from app.db.seed import seed

    seed(os.environ["WAREHOUSE_URL"], force=True)
    yield tmp
    _clear_caches()


@pytest.fixture
def make_service():
    """Build an agent around a given fake LLM."""

    def _make(llm: providers.FakeLLM, **overrides: object) -> service_mod.AgentService:
        settings = get_settings().model_copy(update=overrides)
        return service_mod.make_service(settings, llm, persistent=False, store=Store(":memory:"))

    return _make
