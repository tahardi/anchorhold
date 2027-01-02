from __future__ import annotations

from pathlib import Path

import pytest

from anchorhold import eval_public
from anchorhold.eval_data import EvalError
from anchorhold.eval_public import VM_PROMPT, build_public, public_prompts


@pytest.mark.parametrize(
    "filler, limits, recall, want_vaults, want_vm, want_similarity",
    [
        pytest.param(0, False, {}, [("public", True)], False, 0.45, id="plain"),
        pytest.param(
            20,
            True,
            {"min_similarity": 0.3},
            [("public", True), ("public-off", False), ("filler", True)],
            True,
            0.3,
            id="limits",
        ),
    ],
)
def test_build_public(
    tmp_path: Path,
    embedder,
    filler: int,
    limits: bool,
    recall: dict,
    want_vaults: list[tuple[str, bool]],
    want_vm: bool,
    want_similarity: float,
):
    # when
    config, conn = build_public(tmp_path, recall, embedder, filler=filler, limits=limits)
    indexed = {row[0] for row in conn.execute("SELECT DISTINCT vault FROM notes")}
    conn.close()

    # then
    assert [(v.name, v.recall) for v in config.vaults] == want_vaults
    assert indexed == {name for name, _ in want_vaults}
    assert (config.vault("public").path / "vm-release.md").is_file() == want_vm
    assert config.min_similarity == want_similarity


def test_public_prompts():
    # when
    prompts = public_prompts()

    # then
    assert len(prompts) == 31
    assert prompts[-1] == VM_PROMPT


def test_build_public_missing(tmp_path: Path, embedder, monkeypatch: pytest.MonkeyPatch):
    # given
    monkeypatch.setattr(eval_public, "PUBLIC_VAULT", tmp_path / "missing")

    # when
    with pytest.raises(EvalError, match="finding the public test vault"):
        build_public(tmp_path / "work", {}, embedder)
