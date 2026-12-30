from __future__ import annotations

import json
from pathlib import Path

import pytest

from anchorhold import eval_data
from anchorhold.eval_data import EvalError
from anchorhold.eval_split import split

SESSIONS = [f"s{n}" for n in range(9)]


def _pair(session: str, heading: str) -> dict:
    return {"prompt_id": f"{session}:0", "vault": "personal", "path": "garden.md", "heading": heading, "from": "both"}


def _make(folder: Path, ungraded: int = 0, helpful: int = 9) -> None:
    pool = [_pair(s, h) for s in SESSIONS for h in ("Herbs", "Soil")]
    eval_data.append_jsonl(folder / "pool.jsonl", pool)
    grades = [
        {**pair, "grade": "useful" if pair["heading"] == "Herbs" and n // 2 < helpful else "neutral"}
        for n, pair in enumerate(pool)
    ]
    eval_data.append_jsonl(folder / "grades.jsonl", grades[ungraded:])


@pytest.mark.parametrize(
    "case, error",
    [
        pytest.param("ok", None, id="ok"),
        pytest.param("ungraded", "splitting sessions: 3 pairs are not graded yet", id="ungraded"),
        pytest.param(
            "few-helpful",
            "splitting sessions: only 1 prompts have a helpful section; collect more sessions and grade them",
            id="few-helpful",
        ),
        pytest.param("frozen", "splitting sessions: grades are already frozen", id="frozen"),
    ],
)
def test_split(tmp_path: Path, case: str, error: str | None):
    # given
    _make(tmp_path, ungraded=3 if case == "ungraded" else 0, helpful=1 if case == "few-helpful" else 9)
    if case == "frozen":
        (tmp_path / "grades.frozen").touch()

    # when
    if error:
        with pytest.raises(EvalError) as raised:
            split(tmp_path, seed=4, min_helpful=2)

        # then
        assert str(raised.value) == error
        assert not (tmp_path / "split.json").exists()
        return
    got = split(tmp_path, seed=4, min_helpful=2)

    # then
    assert len(got["tune"]) == 3
    assert len(got["score"]) == 6
    assert sorted(got["tune"] + got["score"]) == SESSIONS
    assert json.loads((tmp_path / "split.json").read_text(encoding="utf-8")) == got
    assert got["seed"] == 4
    assert (tmp_path / "grades.frozen").exists()
    assert eval_data.set_sessions(tmp_path, "tune") == set(got["tune"])


def test_split_same_seed(tmp_path: Path):
    # given
    first, second = tmp_path / "a", tmp_path / "b"
    _make(first)
    _make(second)

    # when
    got = [split(first, seed=7, min_helpful=2), split(second, seed=7, min_helpful=2)]

    # then
    assert got[0] == got[1]
