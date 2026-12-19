from __future__ import annotations

import math
from pathlib import Path

import fastembed
import numpy as np
import pytest

from anchorhold import config as config_mod
from anchorhold.embedder import Embedder


@pytest.mark.parametrize(
    "env_cache_dir, expected_dir",
    [
        pytest.param(None, config_mod.DEFAULT_DB.parent / "models", id="default-next-to-db"),
        pytest.param("custom-cache", Path("custom-cache"), id="env-variable-wins"),
        pytest.param("", config_mod.DEFAULT_DB.parent / "models", id="empty-env-variable-ignored"),
    ],
)
def test_embedder_cache_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env_cache_dir: str | None,
    expected_dir: Path,
) -> None:
    # given
    calls: list[dict] = []

    class RecordingTextEmbedding:
        def __init__(self, **kwargs) -> None:
            calls.append(kwargs)

    monkeypatch.setattr(fastembed, "TextEmbedding", RecordingTextEmbedding)
    monkeypatch.delenv("FASTEMBED_CACHE_PATH", raising=False)
    if env_cache_dir:
        expected_dir = tmp_path / env_cache_dir
        monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(expected_dir))
    elif env_cache_dir is not None:
        monkeypatch.setenv("FASTEMBED_CACHE_PATH", "")

    # when
    Embedder()._load()

    # then
    assert Path(calls[0]["cache_dir"]) == expected_dir


def test_Embedder_embed_splits_long_text() -> None:
    # given
    inputs: list[str] = []

    class StubModel:
        def token_count(self, texts: list[str], **kwargs) -> int:
            return min(256, len(texts[0]))

        def embed(self, texts: list[str], **kwargs):
            inputs.extend(texts)
            return [np.array([float(len(t)), 1.0, 0.0]) for t in texts]

    embedder = Embedder()
    embedder._model = StubModel()
    text = " ".join(f"word{i:03d}" for i in range(126))[:1000]

    # when
    vectors = embedder.embed([text])

    # then
    assert len(text) == 1000
    assert all(embedder._model.token_count([i]) < 256 for i in inputs)
    assert "".join(inputs) == text
    assert len(vectors) == 1
    assert math.sqrt(sum(v * v for v in vectors[0])) == pytest.approx(1.0, abs=1e-6)
