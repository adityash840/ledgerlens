"""Text embeddings.

`fastembed` runs BAAI/bge-small-en-v1.5 locally on ONNX Runtime (CPU, ~70 MB, no API key, no GPU).
`hash` is a dependency-free feature-hashing embedder used in tests and as a fallback when the model can't load.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Protocol

import numpy as np
import structlog

from app.config import get_settings

log = structlog.get_logger(__name__)


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(norms == 0, 1, norms)


class HashEmbedder:
    """Word unigrams + character trigrams hashed into a fixed-size vector (a strong baseline, zero setup)."""

    def __init__(self, dim: int = 768) -> None:
        self.dim = dim
        self.name = f"hash-{dim}"

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        words = re.findall(r"[a-z0-9]+", text.lower())
        feats = words + [f"#{w[i : i + 3]}" for w in words for i in range(max(1, len(w) - 2))]
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        return v

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return _normalize(np.stack([self._vec(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(self._vec(text)[None, :])[0]


class FastEmbedder:
    def __init__(self, model: str) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model)
        self.name = model

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return _normalize(np.stack(list(self._model.passage_embed(texts))).astype(np.float32))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(np.stack(list(self._model.query_embed(text))).astype(np.float32))[0]


@lru_cache
def get_embedder(backend: str | None = None) -> Embedder:
    settings = get_settings()
    backend = backend or settings.embeddings_backend
    if backend == "fastembed":
        try:
            return FastEmbedder(settings.embeddings_model)
        except Exception as e:  # missing extra, no network on first download, etc.
            log.warning("embeddings.fallback", reason=str(e)[:200], using="hash")
    return HashEmbedder()
