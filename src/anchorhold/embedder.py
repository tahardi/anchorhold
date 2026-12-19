"""Lazy local embedding via fastembed (ONNX). No network after first model download.

fastembed's default model is BGE — the model MUST stay pinned to MiniLM so
vectors in the DB stay comparable. A model change requires `index --full`.
"""

from __future__ import annotations

import math
import os
import sys
import threading

from .config import DEFAULT_DB

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
BATCH_SIZE = 256
MAX_TOKENS = 256
MODELS_DIR = DEFAULT_DB.parent / "models"


def cache_dir() -> str:
    return os.environ.get("FASTEMBED_CACHE_PATH") or str(MODELS_DIR)


class Embedder:
    def __init__(self) -> None:
        self._model = None
        self._loading = threading.Lock()
        self._starting = threading.Lock()
        self._loader: threading.Thread | None = None

    def _load(self):
        with self._loading:
            if self._model is None:
                from fastembed import TextEmbedding  # deferred: ~1-2s import + init

                self._model = TextEmbedding(model_name=MODEL_NAME, cache_dir=cache_dir())
        return self._model

    def ready_within(self, seconds: float) -> bool:
        if self._model is not None:
            return True
        with self._starting:
            if self._loader is None or not self._loader.is_alive():
                self._loader = threading.Thread(target=self._load_in_background, daemon=True)
                self._loader.start()
            loader = self._loader
        loader.join(seconds)
        return self._model is not None

    def _load_in_background(self) -> None:
        try:
            self._load()
        except Exception as e:
            print(f"loading embedding model: {type(e).__name__}: {e}", file=sys.stderr)

    @property
    def model_name(self) -> str:
        return MODEL_NAME

    def embed(self, texts: list[str]) -> list[list[float]]:
        pieces = [self._fit(text) for text in texts]
        flat = [p for parts in pieces for p in parts]
        vectors = iter(v.tolist() for v in self._load().embed(flat, batch_size=BATCH_SIZE))
        return [_mean([next(vectors) for _ in parts]) for parts in pieces]

    def _fit(self, text: str) -> list[str]:
        if len(text) < 2 or self._load().token_count([text]) < MAX_TOKENS:
            return [text]
        cut = _middle_space(text)
        return self._fit(text[:cut]) + self._fit(text[cut:])

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


def _middle_space(text: str) -> int:
    mid = len(text) // 2
    spaces = [i for i in (text.rfind(" ", 1, mid + 1), text.find(" ", mid, len(text) - 1)) if i > 0]
    return min(spaces, key=lambda i: abs(i - mid)) if spaces else mid


def _mean(vectors: list[list[float]]) -> list[float]:
    if len(vectors) == 1:
        return vectors[0]
    total = [sum(column) for column in zip(*vectors, strict=True)]
    norm = math.sqrt(sum(v * v for v in total)) or 1.0
    return [v / norm for v in total]
