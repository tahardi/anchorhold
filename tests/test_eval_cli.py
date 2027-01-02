from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

from anchorhold import (
    cli,
    eval_cli,
    eval_data,
    eval_freeze,
    eval_grade,
    eval_pool,
    eval_sessions,
    eval_split,
    eval_suggest,
)
from anchorhold import config as config_mod
from anchorhold.config import Config
from anchorhold.eval_data import EvalError
from anchorhold.indexer import IndexStats


def _fake_freeze(calls: list):
    def freeze(folder: Path, config: Config) -> IndexStats:
        calls.append({"folder": folder, "config": config})
        return IndexStats(chunks=812, warnings=["indexing: note.md: bad front matter"])

    return freeze


def _fake_collect(calls: list):
    def collect(folder: Path, projects: Path, since: date, until: date, prompts: int, seed: int) -> tuple[int, int]:
        calls.append(
            {"folder": folder, "projects": projects, "since": since, "until": until, "prompts": prompts, "seed": seed}
        )
        eval_data.append_jsonl(folder / "possible_misses.jsonl", [{"n": n} for n in range(9)])
        return 14, 301

    return collect


def _fake_pool(calls: list):
    def build_pool(folder: Path) -> tuple[int, int]:
        calls.append({"folder": folder})
        return 288, 2950

    return build_pool


def _fake_split(calls: list):
    def split(folder: Path, seed: int) -> dict:
        calls.append({"folder": folder, "seed": seed})
        return {"seed": seed, "tune": ["a"] * 9, "score": ["b"] * 19}

    return split


def _fake_suggest(calls: list):
    def suggest(folder: Path, batch: int) -> tuple[int, int, float]:
        calls.append({"folder": folder, "batch": batch})
        return (60, 2950, 4.5) if batch == 7 else (0, 0, 0.0)

    return suggest


def _fake_grade(calls: list):
    def grade_pairs(folder: Path) -> int:
        calls.append({"folder": folder})
        pair = {"prompt_id": "s1:0", "vault": "personal", "path": "garden.md", "from": "both"}
        eval_data.append_jsonl(folder / "pool.jsonl", [{**pair, "heading": h} for h in ("Herbs", "Soil", "Lake")])
        eval_data.append_jsonl(folder / "grades.jsonl", [{**pair, "heading": "Herbs", "grade": "useful"}])
        return 120

    return grade_pairs


@pytest.mark.parametrize(
    "name, target, fake, args, want_out, want_call",
    [
        pytest.param(
            "freeze",
            (eval_freeze, "freeze"),
            _fake_freeze,
            [],
            "froze 2 vaults into {folder}; chunks 812\n",
            {},
            id="freeze",
        ),
        pytest.param(
            "collect",
            (eval_sessions, "collect"),
            _fake_collect,
            [
                "--since",
                "2026-12-01",
                "--until",
                "2026-12-20",
                "--prompts",
                "40",
                "--seed",
                "3",
                "--projects",
                "{tmp}/projects",
            ],
            "collected 14 sessions, 301 prompts; 9 possible misses\n",
            {
                "since": date(2026, 12, 1),
                "until": date(2026, 12, 20),
                "prompts": 40,
                "seed": 3,
                "projects": "{tmp}/projects",
            },
            id="collect",
        ),
        pytest.param(
            "pool",
            (eval_pool, "build_pool"),
            _fake_pool,
            [],
            "pooled 288 prompts, 2,950 pairs\n",
            {},
            id="pool",
        ),
        pytest.param(
            "split",
            (eval_split, "split"),
            _fake_split,
            ["--seed", "5"],
            "tune 9 sessions, score 19 sessions\n",
            {"seed": 5},
            id="split",
        ),
        pytest.param(
            "suggest",
            (eval_suggest, "suggest"),
            _fake_suggest,
            ["--batch", "7"],
            "suggested 2,950 pairs in 60 calls, $4.50\n",
            {"batch": 7},
            id="suggest",
        ),
        pytest.param(
            "suggest",
            (eval_suggest, "suggest"),
            _fake_suggest,
            [],
            "nothing to suggest\n",
            {"batch": 5},
            id="suggest-nothing",
        ),
        pytest.param(
            "grade",
            (eval_grade, "grade_pairs"),
            _fake_grade,
            [],
            "graded 120 pairs; 2 left\n",
            {},
            id="grade",
        ),
    ],
)
@pytest.mark.parametrize("with_folder", [True, False], ids=["folder", "default-folder"])
def test_eval_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    shared_config: Config,
    name: str,
    target: tuple,
    fake,
    args: list[str],
    want_out: str,
    want_call: dict,
    with_folder: bool,
):
    # given
    calls: list[dict] = []
    monkeypatch.setattr(*target, fake(calls))
    monkeypatch.setattr(config_mod, "load", lambda path=None: shared_config)
    default = tmp_path / "default-eval"
    monkeypatch.setattr(eval_cli, "DEFAULT_FOLDER", default)
    folder = tmp_path / "eval" if with_folder else default
    argv = ["eval", name, *(a.format(tmp=tmp_path) for a in args)]
    if with_folder:
        argv += ["--folder", str(folder)]

    # when
    code = cli.main(argv)

    # then
    assert code == 0
    captured = capsys.readouterr()
    assert captured.out == want_out.format(folder=folder)
    assert captured.err == ("warning: indexing: note.md: bad front matter\n" if name == "freeze" else "")
    if sys.platform != "win32":
        assert folder.stat().st_mode & 0o777 == 0o700
    assert calls[0]["folder"] == folder
    for key, value in want_call.items():
        assert calls[0][key] == (Path(value.format(tmp=tmp_path)) if isinstance(value, str) else value)
    if name == "freeze":
        assert calls[0]["config"] is shared_config


def test_eval_reports_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    # given
    def fail(folder: Path) -> tuple[int, int]:
        raise EvalError("pooling sections: grades are frozen")

    monkeypatch.setattr(eval_pool, "build_pool", fail)

    # when
    code = cli.main(["eval", "pool", "--folder", str(tmp_path)])

    # then
    assert code == 2
    assert capsys.readouterr().err == "pooling sections: grades are frozen\n"


@pytest.mark.parametrize(
    "mode, warns",
    [
        pytest.param(0o755, sys.platform != "win32", id="open"),
        pytest.param(0o700, False, id="private"),
    ],
)
def test_eval_existing_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: int,
    warns: bool,
):
    # given
    folder = tmp_path / "eval"
    folder.mkdir()
    folder.chmod(mode)
    monkeypatch.setattr(eval_pool, "build_pool", _fake_pool([]))

    # when
    code = cli.main(["eval", "pool", "--folder", str(folder)])

    # then
    assert code == 0
    want = f"warning: {folder} can be read by other users; run chmod 700 on it\n" if warns else ""
    assert capsys.readouterr().err == want
    assert folder.stat().st_mode & 0o777 == mode or sys.platform == "win32"
