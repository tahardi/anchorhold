from __future__ import annotations

import pytest

from anchorhold.eval_score import magnets, score, ungraded


def _added(path: str, chars: int = 200, cut: bool = False) -> dict:
    return {
        "vault": "personal",
        "path": path,
        "heading": path.removesuffix(".md").title(),
        "similarity": 0.5,
        "text": f"{path} text",
        "chars": chars,
        "cut": cut,
        "tags": [],
        "tags_shown": False,
    }


def _row(prompt_id: str, *added: dict) -> dict:
    return {
        "id": prompt_id,
        "session_id": prompt_id.split(":")[0],
        "outcome": "added" if added else "nothing",
        "added": list(added),
    }


def _grade(prompt_id: str, path: str, grade: str, **fields) -> dict:
    heading = path.removesuffix(".md").title()
    return {"prompt_id": prompt_id, "vault": "personal", "path": path, "heading": heading, "grade": grade, **fields}


def test_score():
    # given
    rows = [
        _row("s1:0", _added("tomatoes.md")),
        _row("s1:1", _added("cats.md", cut=True), _added("bread.md", chars=400)),
        _row("s1:2"),
        _row("s2:0", _added("bread.md", chars=400)),
    ]
    grades = [
        _grade("s1:0", "tomatoes.md", "essential"),
        _grade("s1:1", "cats.md", "useful", excerpt_enough=False),
        _grade("s1:1", "bread.md", "distracting"),
        _grade("s2:0", "bread.md", "neutral"),
        _grade("s2:0", "tomatoes.md", "useful"),
    ]

    # when
    metrics = score(rows, grades)

    # then
    assert metrics["prompts"] == 4
    assert metrics["helpful_prompts"] == 3
    assert metrics["hits"] == 2
    assert metrics["helpful_hit_rate"] == 66.7
    assert metrics["noise_rate"] == 50.0
    assert metrics["distracting_rate"] == 25.0
    assert metrics["precision"] == 50.0
    assert metrics["wasted_tokens"] == 50.0
    assert metrics["excerpt_enough"] == 50.0


@pytest.mark.parametrize(
    "path, sessions, listed",
    [
        pytest.param("over-share.md", 2, True, id="over-share"),
        pytest.param("at-share.md", 1, False, id="at-share"),
    ],
)
def test_magnets(path: str, sessions: int, listed: bool):
    # given
    rows = [_row(f"s{n}:0", *([_added(path)] if n < sessions else [])) for n in range(10)]

    # when
    got = magnets(rows)

    # then
    if listed:
        assert got == [
            {
                "vault": "personal",
                "path": path,
                "heading": path.removesuffix(".md").title(),
                "sessions": sessions,
                "share": 20.0,
            }
        ]
    else:
        assert got == []


@pytest.mark.parametrize(
    "grades, listed",
    [
        pytest.param([_grade("s1:0", "tomatoes.md", "useful")], False, id="graded"),
        pytest.param([], True, id="missing"),
        pytest.param([_grade("s1:1", "tomatoes.md", "useful")], True, id="other-prompt"),
    ],
)
def test_ungraded(grades: list[dict], listed: bool):
    # given
    rows = [_row("s1:0", _added("tomatoes.md"))]

    # when
    got = ungraded(rows, grades)

    # then
    want = [
        {
            "prompt_id": "s1:0",
            "vault": "personal",
            "path": "tomatoes.md",
            "heading": "Tomatoes",
            "text": "tomatoes.md text",
            "tags": [],
        }
    ]
    assert got == (want if listed else [])
