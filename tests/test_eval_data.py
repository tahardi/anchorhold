from __future__ import annotations

import json
from pathlib import Path

import pytest

from anchorhold import eval_data
from anchorhold.eval_data import EvalError


def _write_lines(path: Path, lines: list[str]) -> None:
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8", newline="")


@pytest.mark.parametrize(
    "lines, want, error",
    [
        pytest.param(None, [], None, id="missing-file"),
        pytest.param(['{"a": 1}', "", '{"a": 2}'], [{"a": 1}, {"a": 2}], None, id="rows"),
        pytest.param(['{"a": 1}', "not json"], None, "reading prompts.jsonl: line 2 is not JSON", id="bad-line"),
    ],
)
def test_read_jsonl(tmp_path: Path, lines: list[str] | None, want: list[dict] | None, error: str | None):
    # given
    path = tmp_path / "prompts.jsonl"
    if lines is not None:
        _write_lines(path, lines)

    # when
    if error:
        with pytest.raises(EvalError) as raised:
            eval_data.read_jsonl(path)

        # then
        assert str(raised.value) == error
        return
    got = eval_data.read_jsonl(path)

    # then
    assert got == want


def test_append_jsonl(tmp_path: Path):
    # given
    path = tmp_path / "sub" / "pool.jsonl"

    # when
    eval_data.append_jsonl(path, [{"n": 1}])
    eval_data.append_jsonl(path, [{"n": 2}, {"n": 3}])

    # then
    assert eval_data.read_jsonl(path) == [{"n": 1}, {"n": 2}, {"n": 3}]


def test_write_jsonl(tmp_path: Path):
    # given
    path = tmp_path / "pool.jsonl"
    eval_data.append_jsonl(path, [{"n": 1}, {"n": 2}])

    # when
    eval_data.write_jsonl(path, [{"n": 3}])

    # then
    assert eval_data.read_jsonl(path) == [{"n": 3}]
    assert [p.name for p in tmp_path.iterdir()] == ["pool.jsonl"]


def test_graded(tmp_path: Path):
    # given
    pair = {"prompt_id": "s1:0", "vault": "personal", "path": "ideas.md", "heading": "Ideas"}
    other = {**pair, "heading": "Ideas > Garden"}
    eval_data.append_jsonl(
        tmp_path / "grades.jsonl",
        [{**pair, "grade": "neutral"}, {**other, "grade": "useful"}, {**pair, "grade": "essential"}],
    )

    # when
    got = eval_data.graded(tmp_path)

    # then
    assert got == {
        ("s1:0", "personal", "ideas.md", "Ideas"): {**pair, "grade": "essential"},
        ("s1:0", "personal", "ideas.md", "Ideas > Garden"): {**other, "grade": "useful"},
    }


@pytest.mark.parametrize(
    "name, split, want",
    [
        pytest.param("tune", {"seed": 0, "tune": ["a"], "score": ["b", "c"]}, {"a"}, id="tune"),
        pytest.param("score", {"seed": 0, "tune": ["a"], "score": ["b", "c"]}, {"b", "c"}, id="score"),
        pytest.param("tune", None, None, id="missing"),
    ],
)
def test_set_sessions(tmp_path: Path, name: str, split: dict | None, want: set[str] | None):
    # given
    path = tmp_path / "split.json"
    if split is not None:
        path.write_text(json.dumps(split), encoding="utf-8", newline="")

    # when
    if want is None:
        with pytest.raises(EvalError) as raised:
            eval_data.set_sessions(tmp_path, name)

        # then
        assert str(raised.value) == f"reading split.json: not found: {path}; run anchorhold eval split first"
        return
    got = eval_data.set_sessions(tmp_path, name)

    # then
    assert got == want


NO_CONFIG = "reading frozen config: no config.yaml in {folder}; run anchorhold eval freeze"
ENV_SET = "reading frozen config: ANCHORHOLD_VAULT or ANCHORHOLD_DB is set"


@pytest.mark.parametrize(
    "has_config, env, error",
    [
        pytest.param(True, None, None, id="ok"),
        pytest.param(False, None, NO_CONFIG, id="missing"),
        pytest.param(True, "ANCHORHOLD_VAULT", ENV_SET, id="env-set"),
    ],
)
def test_frozen_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    has_config: bool,
    env: str | None,
    error: str | None,
):
    # given
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    if env:
        monkeypatch.setenv(env, str(tmp_path / "elsewhere"))
    copy = tmp_path / "vaults" / "personal"
    copy.mkdir(parents=True)
    if has_config:
        (tmp_path / "config.yaml").write_text(
            f"db: {tmp_path / 'index.db'}\nvaults:\n  - name: personal\n    path: {copy}\n",
            encoding="utf-8",
            newline="",
        )

    # when
    if error:
        with pytest.raises(EvalError) as raised:
            eval_data.frozen_config(tmp_path)

        # then
        assert str(raised.value) == error.format(folder=tmp_path)
        return
    got = eval_data.frozen_config(tmp_path)

    # then
    assert [(v.name, v.path) for v in got.vaults] == [("personal", copy)]
    assert got.db == tmp_path / "index.db"


@pytest.mark.parametrize(
    "frozen, error",
    [
        pytest.param(False, None, id="open"),
        pytest.param(True, "pooling sections: grades are frozen", id="frozen"),
    ],
)
def test_check_open(tmp_path: Path, frozen: bool, error: str | None):
    # given
    if frozen:
        (tmp_path / "grades.frozen").touch()

    # when
    if error:
        with pytest.raises(EvalError) as raised:
            eval_data.check_open(tmp_path, "pooling sections")

        # then
        assert str(raised.value) == error
        return
    eval_data.check_open(tmp_path, "pooling sections")


def _turn(session: str, turn: int) -> dict:
    return {"id": f"{session}:{turn}", "session_id": session, "turn": turn}


@pytest.mark.parametrize(
    "turn, want",
    [
        pytest.param(0, [], id="first"),
        pytest.param(1, ["s1:0"], id="one-before"),
        pytest.param(3, ["s1:1", "s1:2"], id="last-two"),
    ],
)
def test_prompts_before(turn: int, want: list[str]):
    # given
    prompts = [_turn("s1", 3), _turn("s2", 2), _turn("s1", 0), _turn("s1", 2), _turn("s1", 1)]

    # when
    got = eval_data.prompts_before(prompts, _turn("s1", turn))

    # then
    assert [p["id"] for p in got] == want


@pytest.mark.parametrize(
    "heading, want",
    [
        pytest.param("Garden > Herbs", "personal:garden.md > Garden > Herbs", id="heading"),
        pytest.param("", "personal:garden.md", id="no-heading"),
    ],
)
def test_pair_label(heading: str, want: str):
    # when
    got = eval_data.pair_label({"vault": "personal", "path": "garden.md", "heading": heading})

    # then
    assert got == want


@pytest.mark.parametrize(
    "text, want",
    [
        pytest.param("one line", "> one line", id="one-line"),
        pytest.param("first\n## second", "> first\n> ## second", id="lines"),
        pytest.param("", "> ", id="empty"),
    ],
)
def test_quote(text: str, want: str):
    # when
    got = eval_data.quote(text)

    # then
    assert got == want
