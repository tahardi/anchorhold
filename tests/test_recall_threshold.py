import tomllib
from pathlib import Path

import pytest

from anchorhold import db as db_mod
from anchorhold import indexer
from anchorhold.config import Config
from anchorhold.embedder import Embedder
from anchorhold.recall_query import recall_query
from anchorhold.vault_config import VaultConfig

RECALL_VAULT = Path(__file__).parent / "recall_vault"
RECALL_CASES = Path(__file__).parent / "recall_cases.toml"
THRESHOLDS = [round(0.20 + 0.05 * step, 2) for step in range(13)]
TOP_NOTES = 3
CANDIDATES = 50


def _note_similarities(conn, embedder: Embedder, prompt: str) -> list[tuple[str, float]]:
    query = recall_query(prompt)
    if query is None:
        return []
    best: dict[str, float] = {}
    for row in db_mod.vec_search(conn, embedder.embed_one(query), CANDIDATES):
        best.setdefault(row["path"], 1 - row["score"])
    return sorted(best.items(), key=lambda item: -item[1])


def _counts(measured: list[tuple[str | None, list[tuple[str, float]]]], threshold: float) -> tuple[int, int]:
    unrelated = sum(1 for note, notes in measured if note is None and notes and notes[0][1] >= threshold)
    related = sum(
        1
        for note, notes in measured
        if note is not None and any(path == note and sim >= threshold for path, sim in notes[:TOP_NOTES])
    )
    return unrelated, related


@pytest.mark.slow
def test_recall_threshold(tmp_path):
    # given
    with RECALL_CASES.open("rb") as f:
        cases = tomllib.load(f)["cases"]
    config = Config(vaults=[VaultConfig("personal", RECALL_VAULT)], db=tmp_path / "index.db")
    conn = db_mod.connect(config.db)
    embedder = Embedder()
    indexer.run(conn, config, embedder=embedder)

    # when
    measured = [(case.get("note"), _note_similarities(conn, embedder, case["prompt"])) for case in cases]
    indexed = {row["path"] for row in conn.execute("SELECT path FROM notes")}
    conn.close()

    # then
    print(f"\n{embedder.model_name}")
    print("threshold | unrelated with a note (max 1) | related with the right note (min 10)")
    for threshold in THRESHOLDS:
        unrelated, related = _counts(measured, threshold)
        print(f"{threshold:.2f} | {unrelated} | {related}")
    for case, (note, notes) in zip(cases, measured, strict=True):
        top = ", ".join(f"{path} {sim:.3f}" for path, sim in notes[:TOP_NOTES])
        print(f"{case['prompt']}\n  expected {note or 'nothing'}: {top}")
    unrelated, related = _counts(measured, config.min_similarity)
    assert len(cases) == 30
    assert sum(1 for case in cases if "note" in case) == 15
    assert {case["note"] for case in cases if "note" in case} <= indexed
    assert unrelated <= 1
    assert related >= 10
