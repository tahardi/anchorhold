from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from anchorhold import eval_data
from anchorhold.eval_data import EvalError
from anchorhold.eval_grade import grade_pairs, remaining, screen

SOIL = "loosen the soil before planting and add compost"


def _prompt(turn: int) -> dict:
    return {
        "id": f"s1:{turn}",
        "session_id": "s1",
        "turn": turn,
        "kind": "project_task",
        "cwd": "/work/garden",
        "prompt": f"garden question number {turn}",
        "agent": None,
        "description": None,
        "after_compact": False,
    }


def _pair(turn: int, heading: str, text: str, cut: int | None = None, source: str = "both") -> dict:
    return {
        "prompt_id": f"s1:{turn}",
        "vault": "personal",
        "path": "garden.md",
        "heading": heading,
        "text": text,
        "from": source,
        "excerpt_chars": len(text) if cut is None else cut,
    }


def _suggestion(pair: dict, grade: str, enough: bool | None) -> dict:
    keys = ("prompt_id", "vault", "path", "heading")
    return {**{k: pair[k] for k in keys}, "grade": grade, "excerpt_enough": enough}


HERBS = _pair(0, "Herbs", "water herbs in the morning")
SOIL_PAIR = _pair(1, "Soil", SOIL, 12)
LAKE = _pair(2, "Lake", "boats on the lake")
POND = _pair(2, "Pond", "frogs in the pond", source="run")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    eval_data.write_jsonl(tmp_path / "prompts.jsonl", [_prompt(t) for t in range(3)])
    eval_data.write_jsonl(tmp_path / "pool.jsonl", [HERBS, SOIL_PAIR, LAKE])
    eval_data.write_jsonl(
        tmp_path / "suggestions.jsonl",
        [_suggestion(HERBS, "useful", True), _suggestion(SOIL_PAIR, "essential", True)],
    )
    return tmp_path


def _reader(lines: list[str], asked: list[str]):
    left = list(lines)

    def read(prompt: str) -> str:
        asked.append(prompt)
        if not left:
            raise EOFError
        line = left.pop(0)
        if line == "^C":
            raise KeyboardInterrupt
        return line

    return read


@pytest.mark.parametrize(
    "case, lines, want, count",
    [
        pytest.param("accept", [""], [("Herbs", "useful", True)], 1, id="accept"),
        pytest.param("change", ["3"], [("Herbs", "neutral", None)], 1, id="change"),
        pytest.param(
            "helpful-cut-excerpt",
            ["", "2", "n"],
            [("Herbs", "useful", True), ("Soil", "useful", False)],
            2,
            id="helpful-cut-excerpt",
        ),
        pytest.param(
            "helpful-accept-excerpt",
            ["", "1", ""],
            [("Herbs", "useful", True), ("Soil", "essential", True)],
            2,
            id="helpful-accept-excerpt",
        ),
        pytest.param(
            "helpful-over-neutral",
            ["", "1", "", "y"],
            [("Herbs", "useful", True), ("Soil", "essential", True)],
            2,
            id="helpful-over-neutral",
        ),
        pytest.param(
            "bad-excerpt-key",
            ["", "2", "x", "n"],
            [("Herbs", "useful", True), ("Soil", "useful", False)],
            2,
            id="bad-excerpt-key",
        ),
        pytest.param("quit-at-excerpt", ["", "2", "q"], [("Herbs", "useful", True)], 1, id="quit-at-excerpt"),
        pytest.param(
            "undo",
            ["4", "u", "1"],
            [("Herbs", "distracting", None), ("Herbs", "essential", True)],
            1,
            id="undo",
        ),
        pytest.param("undo-first", ["u", ""], [("Herbs", "useful", True)], 1, id="undo-first"),
        pytest.param("bad-key", ["x", ""], [("Herbs", "useful", True)], 1, id="bad-key"),
        pytest.param(
            "no-suggestion",
            ["", "", "", "", "2"],
            [("Herbs", "useful", True), ("Soil", "essential", True), ("Lake", "useful", True)],
            3,
            id="no-suggestion",
        ),
        pytest.param(
            "skip-graded",
            ["", "", ""],
            [("Soil", "neutral", None), ("Herbs", "useful", True), ("Lake", "neutral", None)],
            2,
            id="skip-graded",
        ),
        pytest.param(
            "back-after-skip",
            ["", "u", "3"],
            [("Soil", "neutral", None), ("Herbs", "useful", True), ("Herbs", "neutral", None)],
            1,
            id="back-after-skip",
        ),
        pytest.param("quit-resume", ["", "q"], [("Herbs", "useful", True)], 1, id="quit-resume"),
        pytest.param("interrupt", ["", "^C"], [("Herbs", "useful", True)], 1, id="interrupt"),
        pytest.param("eof", [], [], 0, id="eof"),
        pytest.param("frozen-run-pairs", [""], [("Pond", "neutral", None)], 1, id="frozen-run-pairs"),
        pytest.param("no-suggestions-file", [""], [], 0, id="no-suggestions-file"),
    ],
)
def test_grade_pairs(folder: Path, case: str, lines: list[str], want: list[tuple], count: int):
    # given
    asked: list[str] = []
    shown: list[str] = []
    if case == "frozen-run-pairs":
        (folder / "grades.frozen").touch()
        eval_data.append_jsonl(folder / "pool.jsonl", [POND])
        eval_data.append_jsonl(folder / "suggestions.jsonl", [_suggestion(POND, "neutral", None)])
    if case == "no-suggestions-file":
        (folder / "suggestions.jsonl").unlink()
    if case == "helpful-over-neutral":
        eval_data.append_jsonl(folder / "suggestions.jsonl", [_suggestion(SOIL_PAIR, "neutral", None)])
    if case in ("skip-graded", "back-after-skip"):
        graded_at = "2027-01-01T10:00:00+00:00"
        eval_data.append_jsonl(
            folder / "grades.jsonl",
            [{**_suggestion(SOIL_PAIR, "neutral", None), "graded_at": graded_at}],
        )
        eval_data.append_jsonl(folder / "suggestions.jsonl", [_suggestion(LAKE, "neutral", None)])

    # when
    if case == "no-suggestions-file":
        with pytest.raises(EvalError) as raised:
            grade_pairs(folder, read=_reader(lines, asked), show=shown.append)

        # then
        assert str(raised.value) == "grading pairs: no suggestions.jsonl; run anchorhold eval suggest"
        return
    got = grade_pairs(folder, read=_reader(lines, asked), show=shown.append)

    # then
    rows = eval_data.read_jsonl(folder / "grades.jsonl")
    assert [(r["heading"], r["grade"], r["excerpt_enough"]) for r in rows] == want
    assert got == count
    for row in rows:
        assert datetime.fromisoformat(row["graded_at"]).utcoffset().total_seconds() == 0
    if case == "helpful-cut-excerpt":
        assert asked[-2] == "excerpt holds the needed fact? [Enter = y, y, n] "
    if case == "helpful-over-neutral":
        assert "excerpt holds the needed fact? [y, n] " in asked
        assert "type y or n" in shown
    if case == "bad-excerpt-key":
        assert "type Enter, y or n" in shown
    if case == "undo":
        assert eval_data.graded(folder)[eval_data.pair_key(HERBS)]["grade"] == "essential"
        assert "your grade: distracting" in shown[2]
        assert shown[-1].startswith("pair 2 of 3")
    if case == "undo-first":
        assert shown[1] == "nothing to go back to"
        assert shown[2].startswith("pair 1 of 3")
    if case == "bad-key":
        assert "type Enter, 1-4, u or q" in shown
    if case == "no-suggestion":
        assert sum(1 for text in shown if text.startswith("pair 3 of 3")) == 1
        assert "no suggestion; type 1-4, u or q" in shown
    if case == "skip-graded":
        assert [text.split("\n", 1)[0] for text in shown if text.startswith("pair ")] == ["pair 1 of 3", "pair 3 of 3"]
    if case == "back-after-skip":
        assert [text.split("\n", 1)[0] for text in shown if text.startswith("pair ")] == [
            "pair 1 of 3",
            "pair 3 of 3",
            "pair 1 of 3",
            "pair 3 of 3",
        ]
    if case == "quit-resume":
        assert remaining(folder) == 2
        shown.clear()
        assert grade_pairs(folder, read=_reader(["3"], asked), show=shown.append) == 1
        assert shown[0].startswith("pair 2 of 3")
        assert eval_data.read_jsonl(folder / "grades.jsonl")[-1]["heading"] == "Soil"
        assert remaining(folder) == 1
    if case == "frozen-run-pairs":
        assert shown[0].startswith("pair 1 of 1")
        assert remaining(folder) == 0


@pytest.mark.parametrize(
    "pair, before, suggestion, want_in, want_out",
    [
        pytest.param(
            SOIL_PAIR,
            [_prompt(1), _prompt(2)],
            _suggestion(SOIL_PAIR, "useful", False),
            [
                "garden question number 1",
                "garden question number 2",
                f"{SOIL[:12]}\n--- excerpt cut here ---\n{SOIL[12:]}",
                "suggested: useful (excerpt holds the needed fact: no)",
            ],
            [],
            id="cut-suggested",
        ),
        pytest.param(HERBS, [], None, ["suggested: none"], ["before:", "--- excerpt cut here ---"], id="no-suggestion"),
        pytest.param(
            HERBS,
            [_prompt(2)],
            _suggestion(HERBS, "neutral", None),
            ["water herbs in the morning", "suggested: neutral\n"],
            ["--- excerpt cut here ---", "excerpt holds"],
            id="uncut",
        ),
        pytest.param(
            HERBS,
            [],
            {**_suggestion(HERBS, "essential", True), "graded_at": "2027-01-01T10:00:00+00:00"},
            ["your grade: essential (excerpt holds the needed fact: yes)"],
            ["suggested:"],
            id="own-grade",
        ),
    ],
)
def test_grade_screen(pair: dict, before: list[dict], suggestion: dict | None, want_in: list[str], want_out: list[str]):
    # given
    prompt = _prompt(3)

    # when
    text = screen(pair, prompt, before, suggestion, 1, 3)

    # then
    assert text.startswith("pair 1 of 3")
    assert "garden question number 3" in text
    assert f"section: {eval_data.pair_label(pair)}" in text
    assert "personal:garden.md > " in text
    for want in want_in:
        assert want in text
    for unwanted in want_out:
        assert unwanted not in text
