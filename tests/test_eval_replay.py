from __future__ import annotations

from pathlib import Path

import pytest

from anchorhold import db as db_mod
from anchorhold.eval_data import read_jsonl
from anchorhold.eval_replay import replay
from anchorhold.eval_version import load_version
from anchorhold.recall import Recall


@pytest.fixture
def replayed(eval_folder: Path, embedder) -> dict[str, dict]:
    config = load_version(eval_folder)
    conn = db_mod.connect(config.db)
    try:
        rows, first_ms = replay(conn, config, embedder, read_jsonl(eval_folder / "prompts.jsonl"))
    finally:
        conn.close()
    assert first_ms >= 0
    assert [row["id"] for row in rows] == ["s1:0", "s1:1", "s1:2", "s1:3", "s2:0", "s2:1", "s2:2"]
    return {row["id"]: row for row in rows}


def _context(eval_folder: Path, embedder, prompt: dict) -> str:
    config = load_version(eval_folder)
    conn = db_mod.connect(config.db)
    try:
        attempt = Recall(config, embedder).find(conn, prompt["prompt"], "probe")
    finally:
        conn.close()
    return attempt.found.context if attempt.found else ""


@pytest.mark.parametrize(
    "prompt_id, outcome, adds_tomatoes",
    [
        pytest.param("s1:0", "added", True, id="first-prompt"),
        pytest.param("s1:1", "short", False, id="short"),
        pytest.param("s1:2", None, False, id="repeat-in-session"),
        pytest.param("s1:3", "added", True, id="agent-fresh"),
        pytest.param("s2:0", "added", True, id="new-session"),
        pytest.param("s2:2", "added", True, id="after-compact"),
    ],
)
def test_replay(
    replayed: dict[str, dict],
    eval_folder: Path,
    embedder,
    prompt_id: str,
    outcome: str | None,
    adds_tomatoes: bool,
):
    # when
    row = replayed[prompt_id]

    # then
    if outcome is not None:
        assert row["outcome"] == outcome
    assert ("tomatoes.md" in [a["path"] for a in row["added"]]) is adds_tomatoes
    assert row["ms"] >= 0
    assert row["chars"] == sum(a["chars"] for a in row["added"])
    prompt = next(p for p in read_jsonl(eval_folder / "prompts.jsonl") if p["id"] == prompt_id)
    assert row["chars"] <= len(_context(eval_folder, embedder, prompt))


def test_replay_tags_shown(replayed: dict[str, dict]):
    # when
    added = {a["path"]: a for a in replayed["s2:1"]["added"]}

    # then
    assert added["vm-release.md"]["tags"] == ["xena-vm"]
    assert added["vm-release.md"]["tags_shown"] is True
    assert added["vm-release.md"]["heading"] == "Release Steps"
