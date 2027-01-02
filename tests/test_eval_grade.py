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
        return left.pop(0)

    return read


@pytest.mark.parametrize(
    "case, lines, want",
    [
        pytest.param("accept", [""], [("Herbs", "useful", True)], id="accept"),
        pytest.param("change", ["3"], [("Herbs", "neutral", None)], id="change"),
        pytest.param(
            "helpful-cut-excerpt",
            ["", "2", "n"],
            [("Herbs", "useful", True), ("Soil", "useful", False)],
            id="helpful-cut-excerpt",
        ),
        pytest.param(
            "helpful-accept-excerpt",
            ["", "1", ""],
            [("Herbs", "useful", True), ("Soil", "essential", True)],
            id="helpful-accept-excerpt",
        ),
        pytest.param(
            "undo",
            ["4", "u", "1"],
            [("Herbs", "distracting", None), ("Herbs", "essential", True)],
            id="undo",
        ),
        pytest.param("bad-key", ["x", ""], [("Herbs", "useful", True)], id="bad-key"),
        pytest.param(
            "no-suggestion",
            ["", "", "", "", "2"],
            [("Herbs", "useful", True), ("Soil", "essential", True), ("Lake", "useful", True)],
            id="no-suggestion",
        ),
        pytest.param("quit-resume", ["", "q"], [("Herbs", "useful", True)], id="quit-resume"),
        pytest.param("eof", [], [], id="eof"),
        pytest.param("frozen-run-pairs", [""], [("Pond", "neutral", None)], id="frozen-run-pairs"),
        pytest.param("no-suggestions-file", [""], [], id="no-suggestions-file"),
    ],
)
def test_grade_pairs(folder: Path, case: str, lines: list[str], want: list[tuple]):
    # given
    asked: list[str] = []
    shown: list[str] = []
    if case == "frozen-run-pairs":
        (folder / "grades.frozen").touch()
        eval_data.append_jsonl(folder / "pool.jsonl", [POND])
        eval_data.append_jsonl(folder / "suggestions.jsonl", [_suggestion(POND, "neutral", None)])
    if case == "no-suggestions-file":
        (folder / "suggestions.jsonl").unlink()

    # when
    if case == "no-suggestions-file":
        with pytest.raises(EvalError) as raised:
            grade_pairs(folder, read=_reader(lines, asked), show=shown.append)

        # then
        assert str(raised.value) == "grading pairs: no suggestions.jsonl; run anchorhold eval suggest"
        return
    count = grade_pairs(folder, read=_reader(lines, asked), show=shown.append)

    # then
    rows = eval_data.read_jsonl(folder / "grades.jsonl")
    assert [(r["heading"], r["grade"], r["excerpt_enough"]) for r in rows] == want
    assert count == len({heading for heading, _, _ in want})
    for row in rows:
        assert datetime.fromisoformat(row["graded_at"]).utcoffset().total_seconds() == 0
    if case == "helpful-cut-excerpt":
        assert asked[-2] == "excerpt holds the needed fact? [Enter = y, y, n] "
    if case == "undo":
        assert eval_data.graded(folder)[eval_data.pair_key(HERBS)]["grade"] == "essential"
        assert shown[-1].startswith("pair 2 of 3")
    if case == "bad-key":
        assert "type Enter, 1-4, u or q" in shown
    if case == "no-suggestion":
        assert sum(1 for text in shown if text.startswith("pair 3 of 3")) == 1
        assert "no suggestion; type 1-4, u or q" in shown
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


def test_grade_screen():
    # given
    prompt = _prompt(3)
    before = [_prompt(1), _prompt(2)]
    suggestion = _suggestion(SOIL_PAIR, "useful", False)

    # when
    text = screen(SOIL_PAIR, prompt, before, suggestion, 1, 3)

    # then
    assert text.startswith("pair 1 of 3")
    assert "garden question number 1" in text
    assert "garden question number 2" in text
    assert "garden question number 3" in text
    assert "personal:garden.md > Soil" in text
    assert f"{SOIL[:12]}\n--- excerpt cut here ---\n{SOIL[12:]}" in text
    assert "suggested: useful" in text
