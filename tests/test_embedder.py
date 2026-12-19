from __future__ import annotations

import math
import threading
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


def _unit(text: str) -> list[float]:
    return [math.cos(len(text)), math.sin(len(text)), 0.0]


SPACED = " ".join(f"word{i:03d}" for i in range(126))[:1000]
UNBROKEN = "x" * 1000


@pytest.mark.parametrize(
    "texts, want_pieces",
    [
        pytest.param([SPACED], 5, id="long-text-with-spaces"),
        pytest.param([UNBROKEN], 4, id="long-text-without-spaces"),
        pytest.param(["short one", UNBROKEN, "another short text"], 6, id="short-and-long-in-one-call"),
        pytest.param(["x" * 255], 1, id="one-token-under-limit"),
        pytest.param(["x" * 256], 2, id="at-limit"),
    ],
)
def test_Embedder_embed_splits_long_text(texts: list[str], want_pieces: int) -> None:
    # given
    inputs: list[str] = []

    class StubModel:
        def token_count(self, texts: list[str], **kwargs) -> int:
            return min(256, len(texts[0]))

        def embed(self, texts: list[str], **kwargs):
            inputs.extend(texts)
            return [np.array(_unit(t)) for t in texts]

    embedder = Embedder()
    embedder._model = StubModel()

    # when
    vectors = embedder.embed(texts)

    # then
    assert all(embedder._model.token_count([i]) < 256 for i in inputs)
    assert "".join(inputs) == "".join(texts)
    assert len(inputs) == want_pieces
    assert len(vectors) == len(texts)
    for text, vector in zip(texts, vectors, strict=True):
        assert math.sqrt(sum(v * v for v in vector)) == pytest.approx(1.0, abs=1e-6)
        if len(text) < 256:
            assert vector == pytest.approx(_unit(text))
    if " " not in "".join(texts):
        assert max(len(i) for i in inputs) - min(len(i) for i in inputs) <= 1


def test_Embedder_ready_within(monkeypatch: pytest.MonkeyPatch) -> None:
    # given
    release = threading.Event()
    loads: list[dict] = []

    class SlowTextEmbedding:
        def __init__(self, **kwargs) -> None:
            loads.append(kwargs)
            release.wait(5)

    monkeypatch.setattr(fastembed, "TextEmbedding", SlowTextEmbedding)
    embedder = Embedder()

    # when
    early = embedder.ready_within(0.05)
    other = threading.Thread(target=embedder.ready_within, args=(0.05,))
    other.start()
    other.join()
    release.set()
    late = embedder.ready_within(5)

    # then
    assert (early, late) == (False, True)
    assert len(loads) == 1


def test_Embedder_ready_within_retries(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # given
    attempts: list[int] = []

    class FlakyTextEmbedding:
        def __init__(self, **kwargs) -> None:
            attempts.append(1)
            if len(attempts) == 1:
                raise OSError("network unreachable")

    monkeypatch.setattr(fastembed, "TextEmbedding", FlakyTextEmbedding)
    embedder = Embedder()

    # when
    failed = embedder.ready_within(5)
    retried = embedder.ready_within(5)

    # then
    assert (failed, retried) == (False, True)
    assert capsys.readouterr().err == "loading embedding model: OSError: network unreachable\n"
