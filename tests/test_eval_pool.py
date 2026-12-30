from __future__ import annotations

import dataclasses
from collections import Counter
from pathlib import Path

import pytest

from anchorhold import eval_data, recall
from anchorhold.config import Config
from anchorhold.eval_freeze import freeze
from anchorhold.eval_pool import build_pool, excerpt_chars
from anchorhold.recall import Hit
from anchorhold.vault_config import VaultConfig

PROMPT = "how should I water the herb garden soil"
MISS = {"session_id": "s1", "turn": 0, "vault": "personal", "path": "lake.md"}


def _note(folder: Path, name: str, heading: str, body: str) -> None:
    (folder / name).write_text(f"# {heading}\n\n{body}\n", encoding="utf-8", newline="")


@pytest.fixture
def folder(tmp_path: Path, embedder, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    personal, archive = tmp_path / "personal", tmp_path / "archive"
    personal.mkdir()
    archive.mkdir()
    _note(personal, "note00.md", "Watering", "water herb garden soil")
    for n in range(1, 13):
        _note(personal, f"note{n:02}.md", f"Topic {n}", "water herb garden " + " ".join(f"w{n}x{i}" for i in range(n)))
    _note(personal, "zoo.md", "Zoo", "zebra quokka narwhal")
    _note(personal, "lake.md", "Lake", "boats and fishing on a quiet morning")
    _note(archive, "old.md", "Old", "water herb garden soil")
    config = Config(
        vaults=[VaultConfig("personal", personal), VaultConfig("archive", archive, recall=False)],
        db=tmp_path / "unused.db",
    )
    eval_folder = tmp_path / "eval"
    freeze(eval_folder, config, embedder)
    return eval_folder


def _prompt(turn: int, prompt: str, **extra) -> dict:
    row = {"id": f"s1:{turn}", "session_id": "s1", "turn": turn, "kind": None, "prompt": prompt}
    return {**row, "agent": None, "description": None, **extra}


@pytest.mark.parametrize(
    "case",
    [
        "limits",
        "both",
        "recall-off",
        "short-prompt",
        "agent-description",
        "miss",
        "miss-twice",
        "miss-in-top",
        "miss-recall-off",
        "rerun",
        "frozen",
    ],
)
def test_build_pool(folder: Path, embedder, case: str):
    # given
    prompts = [
        _prompt(0, PROMPT),
        _prompt(1, "yes go"),
        _prompt(2, "find watering notes please", kind="agent", agent="Explore", description="zebra quokka narwhal"),
    ]
    eval_data.append_jsonl(folder / "prompts.jsonl", prompts)
    eval_data.append_jsonl(
        folder / "possible_misses.jsonl",
        [
            {**MISS, "tool": "get_note", "heading": "Lake"},
            {**MISS, "tool": "search", "heading": "Nope"},
            {**MISS, "tool": "search", "heading": "Lake"},
            {**MISS, "tool": "search", "path": "note00.md", "heading": "Watering"},
            {**MISS, "tool": "search", "vault": "archive", "path": "old.md", "heading": "Old"},
        ],
    )

    if case == "frozen":
        (folder / "grades.frozen").touch()

    # when
    if case == "frozen":
        with pytest.raises(eval_data.EvalError) as raised:
            build_pool(folder, embedder)

        # then
        assert str(raised.value) == "pooling sections: grades are frozen"
        assert not (folder / "pool.jsonl").exists()
        return
    got = build_pool(folder, embedder)

    # then
    rows = eval_data.read_jsonl(folder / "pool.jsonl")
    first = [r for r in rows if r["prompt_id"] == "s1:0"]
    sources = Counter(r["from"] for r in first)
    if case == "limits":
        assert sources["similarity"] + sources["both"] <= 8
        assert sources["keyword"] + sources["both"] <= 4
        assert len({(r["vault"], r["path"], r["heading"]) for r in first}) == len(first)
        assert sources["similarity"] + sources["keyword"] + sources["both"] == 12 - sources["both"]
    elif case == "both":
        assert {r["path"]: r["from"] for r in first}["note00.md"] == "both"
    elif case == "recall-off":
        assert all(r["vault"] == "personal" for r in rows)
    elif case == "short-prompt":
        assert not [r for r in rows if r["prompt_id"] == "s1:1"]
        assert got == (2, len(rows))
    elif case == "miss-twice":
        assert [r["path"] for r in first].count("lake.md") == 1
    elif case == "miss-in-top":
        assert {r["path"]: r["from"] for r in first}["note00.md"] == "both"
    elif case == "miss-recall-off":
        assert "old.md" not in {r["path"] for r in first}
    elif case == "agent-description":
        assert "zoo.md" in {r["path"] for r in rows if r["prompt_id"] == "s1:2"}
    elif case == "miss":
        assert [(r["path"], r["heading"], r["from"]) for r in first if r["from"] == "miss"] == [
            ("lake.md", "Lake", "miss")
        ]
        lake = next(r for r in first if r["path"] == "lake.md")
        assert lake["text"] == "boats and fishing on a quiet morning"
        assert lake["excerpt_chars"] == len(lake["text"])
    else:
        eval_data.append_jsonl(
            folder / "prompts.jsonl", [{**_prompt(3, "what soil suits a herb garden"), "id": "s1:3"}]
        )
        assert build_pool(folder, embedder)[0] == 1
        again = eval_data.read_jsonl(folder / "pool.jsonl")
        assert again[: len(rows)] == rows
        assert {r["prompt_id"] for r in again[len(rows) :]} == {"s1:3"}


def test_build_pool_without_prompts(folder: Path, embedder):
    # when
    with pytest.raises(eval_data.EvalError) as raised:
        build_pool(folder, embedder)

    # then
    assert str(raised.value) == "pooling sections: no prompts.jsonl; run anchorhold eval collect"


LONG = "word " * 300


@pytest.mark.parametrize(
    "hit",
    [
        pytest.param(Hit("personal", "a.md", "A", [], "short text", 0.9), id="fits"),
        pytest.param(Hit("personal", "a.md", "A", [], LONG, 0.9), id="cut"),
        pytest.param(Hit("personal", "a.md", "A", ["garden", "plants"], LONG, 0.9), id="tags"),
    ],
)
def test_excerpt_chars(hit: Hit):
    # when
    kept = excerpt_chars(hit)

    # then
    shown = recall._context([hit, hit, hit])
    if kept == len(hit.text):
        assert hit.text in shown
        return
    assert hit.text[:kept] + "…" in shown
    assert hit.text[: kept + 1] + "…" not in shown
    assert kept < len(hit.text)
    if hit.tags:
        assert kept < excerpt_chars(dataclasses.replace(hit, tags=[]))
