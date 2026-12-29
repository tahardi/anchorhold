from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from anchorhold import recall_log
from anchorhold.recall import Attempt, Candidate, Found, Hit

NOTE_TEXT = "the secret ingredient is smoked paprika"
NOW = datetime(2026, 12, 19, 9, 30).astimezone()
SETTINGS = {"min_similarity": 0.45, "model": "mini", "version": "0.1.0", "vaults": ["personal"]}
HIT = Hit("personal", "kitchen/soup.md", "Soup > Spices", ["cooking"], NOTE_TEXT, 0.61234, "description")
ADDED = Attempt(
    "added",
    Found(context="x" * 120, notice="anchorhold: added kitchen/soup.md > Soup > Spices", hits=[HIT], cut=[True]),
    [
        Candidate("personal", "kitchen/soup.md", "Soup > Spices", 0.61234, "description", "added"),
        Candidate("shared", "garden.md", "", 0.3, "prompt", "below_cutoff"),
    ],
    7,
)
NOTHING = Attempt("nothing", None, [Candidate("shared", "garden.md", "", 0.3, "prompt", "below_cutoff")], 5)


def _lines(folder: Path) -> list[dict]:
    text = (folder / "recall-2026-12-19.jsonl").read_text(encoding="utf-8")
    assert NOTE_TEXT not in text
    return [json.loads(line) for line in text.splitlines()]


@pytest.mark.parametrize(
    "attempt, agent, want",
    [
        pytest.param(
            ADDED,
            None,
            {
                "agent": None,
                "outcome": "added",
                "query_words": 7,
                "candidates": [
                    {
                        "vault": "personal",
                        "path": "kitchen/soup.md",
                        "heading": "Soup > Spices",
                        "similarity": 0.6123,
                        "search": "description",
                        "outcome": "added",
                    },
                    {
                        "vault": "shared",
                        "path": "garden.md",
                        "heading": "",
                        "similarity": 0.3,
                        "search": "prompt",
                        "outcome": "below_cutoff",
                    },
                ],
                "added_chars": 120,
                "cut": [True],
            },
            id="added",
        ),
        pytest.param(
            NOTHING,
            None,
            {
                "agent": None,
                "outcome": "nothing",
                "query_words": 5,
                "candidates": [
                    {
                        "vault": "shared",
                        "path": "garden.md",
                        "heading": "",
                        "similarity": 0.3,
                        "search": "prompt",
                        "outcome": "below_cutoff",
                    }
                ],
                "added_chars": 0,
                "cut": [],
            },
            id="nothing",
        ),
        pytest.param(
            Attempt("short", None, [], 0),
            "Explore",
            {"agent": "Explore", "outcome": "short", "query_words": 0, "candidates": [], "added_chars": 0, "cut": []},
            id="agent",
        ),
    ],
)
def test_write_recall(tmp_path: Path, attempt: Attempt, agent: str | None, want: dict):
    # given
    ms = 42

    # when
    recall_log.write_recall("session-1", attempt, SETTINGS, ms, agent=agent, folder=tmp_path, now=NOW)

    # then
    assert _lines(tmp_path) == [
        {
            "kind": "recall",
            "time": NOW.isoformat(timespec="seconds"),
            "session_id": "session-1",
            "agent": want["agent"],
            "outcome": want["outcome"],
            "query_words": want["query_words"],
            "ms": 42,
            "settings": SETTINGS,
            "candidates": want["candidates"],
            "added_chars": want["added_chars"],
            "cut": want["cut"],
        }
    ]


def test_write_search(tmp_path: Path):
    # given
    results = [{"vault": "personal", "path": "kitchen/soup.md", "heading": "Soup > Spices"}]

    # when
    recall_log.write_search("session-1", "soup spices", "hybrid", None, results, folder=tmp_path, now=NOW)

    # then
    assert _lines(tmp_path) == [
        {
            "kind": "search",
            "time": NOW.isoformat(timespec="seconds"),
            "session_id": "session-1",
            "query": "soup spices",
            "mode": "hybrid",
            "vault": None,
            "results": results,
        }
    ]


def test_write_get_note(tmp_path: Path):
    # given
    path = "kitchen/soup.md"

    # when
    recall_log.write_get_note("session-1", "personal", path, "Spices", 2, folder=tmp_path, now=NOW)

    # then
    assert _lines(tmp_path) == [
        {
            "kind": "get_note",
            "time": NOW.isoformat(timespec="seconds"),
            "session_id": "session-1",
            "vault": "personal",
            "path": path,
            "heading": "Spices",
            "part": 2,
        }
    ]


def test_write_appends(tmp_path: Path):
    # given
    recall_log.write_recall("session-1", NOTHING, SETTINGS, 1, folder=tmp_path, now=NOW)

    # when
    recall_log.write_search("session-2", "soup", "keyword", None, [], folder=tmp_path, now=NOW)

    # then
    assert [line["session_id"] for line in _lines(tmp_path)] == ["session-1", "session-2"]


def test_write_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    # given
    folder = tmp_path / "not-a-folder"
    folder.write_text("", encoding="utf-8", newline="")

    # when
    recall_log.write_recall("session-1", ADDED, SETTINGS, 1, folder=folder)

    # then
    err = capsys.readouterr().err
    assert err.startswith("writing recall log:")
    assert NOTE_TEXT not in err


def test_prune(tmp_path: Path):
    # given
    today = date(2026, 12, 19)
    names = {
        f"recall-{today - timedelta(days=31)}.jsonl": False,
        f"recall-{today - timedelta(days=30)}.jsonl": True,
        f"recall-{today - timedelta(days=29)}.jsonl": True,
        "recall-notes.jsonl": True,
        "recall-2026-13-45.jsonl": True,
        "index.db": True,
        "cron.log": True,
    }
    for name in names:
        (tmp_path / name).write_text("", encoding="utf-8", newline="")

    # when
    recall_log.prune(folder=tmp_path, today=today)

    # then
    assert {name: (tmp_path / name).exists() for name in names} == names


def test_prune_missing_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    # given
    folder = tmp_path / "missing"

    # when
    recall_log.prune(folder=folder, today=date(2026, 12, 19))

    # then
    assert capsys.readouterr().err == ""
    assert not folder.exists()


def test_prune_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    # given
    today = date(2026, 12, 19)
    old = tmp_path / f"recall-{today - timedelta(days=40)}.jsonl"
    older = tmp_path / f"recall-{today - timedelta(days=50)}.jsonl"
    old.write_text("", encoding="utf-8", newline="")
    older.write_text("", encoding="utf-8", newline="")

    def refuse(self, missing_ok=False):
        raise PermissionError("file in use")

    monkeypatch.setattr(Path, "unlink", refuse)

    # when
    recall_log.prune(folder=tmp_path, today=today)

    # then
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 2
    assert all(line.startswith("deleting recall log:") for line in err)
