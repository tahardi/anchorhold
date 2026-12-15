"""Lazy local embedding via fastembed (ONNX). No network after first model download.

fastembed's default model is BGE — the model MUST stay pinned to MiniLM so
vectors in the DB stay comparable. A model change requires `index --full`.
"""

from __future__ import annotations

import os

from .config import DEFAULT_DB

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
BATCH_SIZE = 256
MODELS_DIR = DEFAULT_DB.parent / "models"


def cache_dir() -> str:
    return os.environ.get("FASTEMBED_CACHE_PATH") or str(MODELS_DIR)


class Embedder:
    def __init__(self) -> None:
        self._model = None

    def _load(self):
        if self._model is None:
            from fastembed import TextEmbedding  # deferred: ~1-2s import + init

            self._model = TextEmbedding(model_name=MODEL_NAME, cache_dir=cache_dir())
        return self._model

    @property
    def model_name(self) -> str:
        return MODEL_NAME

    def embed(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        return [v.tolist() for v in model.embed(texts, batch_size=BATCH_SIZE)]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
