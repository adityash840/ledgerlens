"""Hybrid schema retrieval: BM25 (exact terms like 'DSO', 'SKU') + dense vectors (meaning, e.g. 'money owed to us'),
merged with Reciprocal Rank Fusion. Retrieved documents vote for the tables the SQL will need."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

import numpy as np
from rank_bm25 import BM25Okapi

from app.config import get_settings
from app.retrieval.embeddings import Embedder, get_embedder
from app.semantic.catalog import Catalog, Doc, Example, Metric, load_catalog

Mode = Literal["bm25", "vector", "hybrid"]
RRF_K = 60
# How strongly each kind of document votes for the tables it mentions.
KIND_WEIGHT = {"table": 1.0, "metric": 0.9, "example": 0.6}
STOP = {
    "the",
    "a",
    "an",
    "of",
    "in",
    "for",
    "by",
    "to",
    "and",
    "or",
    "is",
    "are",
    "was",
    "were",
    "what",
    "which",
    "how",
    "many",
    "much",
    "show",
    "me",
    "list",
    "give",
    "each",
    "per",
    "with",
    "on",
    "do",
    "does",
    "we",
    "our",
    "us",
    "last",
    "this",
    "that",
    "from",
    "at",
    "be",
    "all",
    "top",
    "has",
    "have",
    "it",
}


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    out = []
    for w in words:
        if w in STOP:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


@dataclass
class Retrieved:
    tables: list[str]
    metrics: list[Metric]
    examples: list[Example]
    ranked_docs: list[tuple[str, float]] = field(default_factory=list)


class HybridRetriever:
    def __init__(self, catalog: Catalog, embedder: Embedder) -> None:
        self.catalog = catalog
        self.embedder = embedder
        self.docs: list[Doc] = catalog.docs()
        self.bm25 = BM25Okapi([tokenize(d.text) for d in self.docs])
        self.vectors = embedder.embed_documents([d.text for d in self.docs])

    def rank(self, query: str, mode: Mode = "hybrid") -> list[tuple[int, float]]:
        """Document indices with a score, best first."""
        n = len(self.docs)
        bm = self.bm25.get_scores(tokenize(query))
        vec = self.vectors @ self.embedder.embed_query(query)
        if mode == "bm25":
            order = np.argsort(-bm)
            return [(int(i), float(bm[i])) for i in order if bm[i] > 0] or [(int(i), 0.0) for i in order]
        if mode == "vector":
            order = np.argsort(-vec)
            return [(int(i), float(vec[i])) for i in order]
        fused = np.zeros(n)
        for scores in (bm, vec):
            for rank, i in enumerate(np.argsort(-scores)):
                fused[i] += 1.0 / (RRF_K + rank + 1)
        order = np.argsort(-fused)
        return [(int(i), float(fused[i])) for i in order]

    def rank_tables(self, query: str, mode: Mode = "hybrid", depth: int = 12) -> list[str]:
        votes: dict[str, float] = {}
        for pos, (i, _) in enumerate(self.rank(query, mode)[:depth]):
            d = self.docs[i]
            for t in d.tables:
                votes[t] = votes.get(t, 0.0) + KIND_WEIGHT[d.kind] / (pos + 1)
        return sorted(votes, key=lambda t: -votes[t])

    def retrieve(
        self, query: str, mode: Mode = "hybrid", top_tables: int | None = None, top_examples: int | None = None
    ) -> Retrieved:
        settings = get_settings()
        top_tables = top_tables or settings.retrieval_top_tables
        top_examples = top_examples or settings.retrieval_top_examples
        ranked = self.rank(query, mode)
        tables = self.catalog.expand(self.rank_tables(query, mode)[:top_tables], limit=top_tables + 2)
        metrics = [
            self.catalog.metrics[self.docs[i].id.split(":", 1)[1]] for i, _ in ranked[:10] if self.docs[i].kind == "metric"
        ][:3]
        examples = [
            self.catalog.examples[int(self.docs[i].id.split(":", 1)[1])] for i, _ in ranked if self.docs[i].kind == "example"
        ][:top_examples]
        return Retrieved(tables, metrics, examples, [(self.docs[i].id, round(s, 4)) for i, s in ranked[:8]])


@lru_cache
def get_retriever() -> HybridRetriever:
    return HybridRetriever(load_catalog(), get_embedder())
