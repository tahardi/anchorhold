from __future__ import annotations

from pathlib import Path

import fastembed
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
