from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from anchorhold import recall_log
from anchorhold.recall import Hit

NOTE_TEXT = "the secret ingredient is smoked paprika"
HITS = [
    Hit("personal", "kitchen/soup.md", "Soup > Spices", ["cooking"], NOTE_TEXT, 0.61234, "description"),
    Hit("shared", "garden.md", "", [], NOTE_TEXT, 0.5),
]


@pytest.mark.parametrize(
    "kwargs, want_agent",
    [
        pytest.param({}, None, id="typed-prompt"),
        pytest.param({"agent": "Explore"}, "Explore", id="agent"),
    ],
)
def test_write(tmp_path: Path, kwargs: dict, want_agent: str | None):
    # given
    now = datetime(2026, 12, 19, 9, 30).astimezone()

    # when
    recall_log.write("session-1", HITS, folder=tmp_path, now=now, **kwargs)

    # then
    text = (tmp_path / "recall-2026-12-19.jsonl").read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert lines == [
        {
            "time": now.isoformat(timespec="seconds"),
            "session_id": "session-1",
            "vault": "personal",
            "path": "kitchen/soup.md",
            "heading": "Soup > Spices",
            "similarity": 0.6123,
            "agent": want_agent,
            "search": "description",
        },
        {
            "time": now.isoformat(timespec="seconds"),
            "session_id": "session-1",
            "vault": "shared",
            "path": "garden.md",
            "heading": "",
            "similarity": 0.5,
            "agent": want_agent,
            "search": "prompt",
        },
    ]
    assert NOTE_TEXT not in text


def test_write_appends(tmp_path: Path):
    # given
    now = datetime(2026, 12, 19, 9, 30).astimezone()
    recall_log.write("session-1", HITS[:1], folder=tmp_path, now=now)

    # when
    recall_log.write("session-2", HITS[:1], folder=tmp_path, now=now)

    # then
    lines = (tmp_path / "recall-2026-12-19.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["session_id"] for line in lines] == ["session-1", "session-2"]


def test_write_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    # given
    folder = tmp_path / "not-a-folder"
    folder.write_text("", encoding="utf-8", newline="")

    # when
    recall_log.write("session-1", HITS, folder=folder)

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
