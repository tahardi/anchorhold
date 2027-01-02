from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path

import pytest

from anchorhold import eval_data
from anchorhold.eval_data import EvalError
from anchorhold.eval_sessions import collect, read_session

CWD = "/work/garden"
SEARCH = "mcp__plugin_anchorhold_anchorhold__anchorhold_search"
GET_NOTE = "mcp__plugin_anchorhold_anchorhold__anchorhold_get_note"


def human(text: str, when: str = "2026-12-01T09:00:00Z") -> dict:
    return {
        "type": "user",
        "origin": {"kind": "human"},
        "isSidechain": False,
        "cwd": CWD,
        "timestamp": when,
        "message": {"role": "user", "content": text},
    }


def tool_use(name: str, tool_id: str, tool_input: dict) -> dict:
    return {
        "type": "assistant",
        "isSidechain": False,
        "cwd": CWD,
        "message": {"content": [{"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}]},
    }


def tool_result(tool_id: str, content: object) -> dict:
    return {
        "type": "user",
        "isSidechain": False,
        "cwd": CWD,
        "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "content": content}]},
    }


def prompt_row(turn: int, prompt: str, **extra) -> dict:
    return {
        "id": f"s1:{turn}",
        "session_id": "s1",
        "turn": turn,
        "kind": None,
        "cwd": CWD,
        "prompt": prompt,
        "agent": None,
        "description": None,
        "after_compact": False,
        **extra,
    }


def miss(turn: int, tool: str, path: str, heading: str) -> dict:
    return {"session_id": "s1", "turn": turn, "tool": tool, "vault": "personal", "path": path, "heading": heading}


def _write(path: Path, lines: list[dict]) -> None:
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8", newline="")


HERBS = {"vault": "personal", "path": "garden.md", "heading": "Garden > Herbs"}
HITS = [HERBS, {"vault": "personal", "path": "a.md", "heading": "A"}]
FIRST = "how do I water the herb garden"
SECOND = "and what about the tomato plants"
AGENT_INPUT = {"prompt": "find notes on watering herbs", "subagent_type": "Explore", "description": "find herb notes"}
SLASH = "<command-name>/x</command-name>\n<command-message>x</command-message>\n<command-args>a b c</command-args>"
SUBAGENT_LINES = [
    {**tool_use(GET_NOTE, "g1", HERBS), "isSidechain": True},
    {**tool_use("Agent", "a9", {"prompt": "nested agent prompt here"}), "isSidechain": True},
]


@pytest.mark.parametrize(
    "lines, want_prompts, want_misses",
    [
        pytest.param([human(FIRST)], [prompt_row(0, FIRST)], [], id="user-prompt"),
        pytest.param(
            [human(FIRST), {**human(SECOND), "isSidechain": True}],
            [prompt_row(0, FIRST)],
            [],
            id="sidechain-human-skipped",
        ),
        pytest.param(
            [human("<command-name>/x</command-name>\n<command-args></command-args>")],
            [prompt_row(0, "/x", kind="follow_up")],
            [],
            id="slash-command-no-args",
        ),
        pytest.param(
            [human(FIRST), tool_use(SEARCH, "t1", {"query": "herbs"}), human(SECOND)],
            [prompt_row(0, FIRST), prompt_row(1, SECOND)],
            [],
            id="search-without-result",
        ),
        pytest.param(
            [human(FIRST), tool_use(SEARCH, "t1", {"query": "herbs"}), tool_result("t1", "error: index busy")],
            [prompt_row(0, FIRST)],
            [],
            id="search-result-not-json",
        ),
        pytest.param(
            [human(FIRST), tool_use("Agent", "z9", AGENT_INPUT)],
            [
                prompt_row(0, FIRST),
                prompt_row(1, AGENT_INPUT["prompt"], kind="agent", agent="Explore", description="find herb notes"),
            ],
            [],
            id="subagent-of-other-call-ignored",
        ),
        pytest.param(
            [human(SLASH)],
            [prompt_row(0, "/x a b c")],
            [],
            id="slash-command",
        ),
        pytest.param(
            [human(FIRST), {**human("caveat text here now"), "isMeta": True}],
            [prompt_row(0, FIRST)],
            [],
            id="meta-skipped",
        ),
        pytest.param(
            [human(FIRST), tool_result("t1", "some tool output here")],
            [prompt_row(0, FIRST)],
            [],
            id="tool-result-skipped",
        ),
        pytest.param(
            [human(FIRST), {**human("<task-notification>done</task-notification> ok go"), "origin": {"kind": "task"}}],
            [prompt_row(0, FIRST)],
            [],
            id="task-notification-skipped",
        ),
        pytest.param(
            [
                human(FIRST),
                tool_use("Agent", "b1", AGENT_INPUT),
                tool_use("Agent", "b1", AGENT_INPUT),
                tool_use("Agent", "b2", {"prompt": "plan the herb bed", "description": "plan bed"}),
            ],
            [
                prompt_row(0, FIRST),
                prompt_row(1, AGENT_INPUT["prompt"], kind="agent", agent="Explore", description="find herb notes"),
                prompt_row(2, "plan the herb bed", kind="agent", agent="general-purpose", description="plan bed"),
            ],
            [],
            id="agent-prompt",
        ),
        pytest.param(
            [
                human(FIRST),
                human(SECOND),
                tool_use(SEARCH, "t1", {"query": "herbs"}),
                tool_result("t1", json.dumps(HITS)),
            ],
            [prompt_row(0, FIRST), prompt_row(1, SECOND)],
            [miss(1, "search", "garden.md", "Garden > Herbs"), miss(1, "search", "a.md", "A")],
            id="search-miss",
        ),
        pytest.param(
            [
                human(FIRST),
                tool_use(SEARCH, "t1", {"query": "herbs"}),
                tool_result("t1", [{"type": "text", "text": json.dumps({"result": json.dumps(HITS[:1])})}]),
            ],
            [prompt_row(0, FIRST)],
            [miss(0, "search", "garden.md", "Garden > Herbs")],
            id="wrapped-search-result",
        ),
        pytest.param(
            [
                human(FIRST),
                tool_use("mcp__anchorhold__anchorhold_get_note", "t1", HERBS),
                tool_use(GET_NOTE, "t2", {"vault": "personal", "path": "garden.md"}),
            ],
            [prompt_row(0, FIRST)],
            [miss(0, "get_note", "garden.md", "Garden > Herbs")],
            id="old-tool-name",
        ),
        pytest.param(
            [human(FIRST), tool_use("Agent", "a1", AGENT_INPUT), human(SECOND)],
            [
                prompt_row(0, FIRST),
                prompt_row(1, AGENT_INPUT["prompt"], kind="agent", agent="Explore", description="find herb notes"),
                prompt_row(2, SECOND),
            ],
            [miss(1, "get_note", "garden.md", "Garden > Herbs")],
            id="subagent-miss",
        ),
        pytest.param(
            [human(FIRST), {"type": "system", "subtype": "compact_boundary"}, human(SECOND)],
            [prompt_row(0, FIRST), prompt_row(1, SECOND, after_compact=True)],
            [],
            id="after-compact",
        ),
        pytest.param(
            [human(FIRST), human("yes go")],
            [prompt_row(0, FIRST), prompt_row(1, "yes go", kind="follow_up")],
            [],
            id="short-is-follow-up",
        ),
    ],
)
def test_read_session(tmp_path: Path, lines: list[dict], want_prompts: list[dict], want_misses: list[dict]):
    # given
    path = tmp_path / "s1.jsonl"
    _write(path, lines)
    subagents = tmp_path / "s1" / "subagents"
    subagents.mkdir(parents=True)
    (subagents / "agent-x1.meta.json").write_text(json.dumps({"toolUseId": "a1"}), encoding="utf-8", newline="")
    _write(subagents / "agent-x1.jsonl", SUBAGENT_LINES)

    # when
    session = read_session(path)

    # then
    assert session.session_id == "s1"
    assert session.started == date(2026, 12, 1)
    assert session.cwds == {CWD}
    assert session.prompts == want_prompts
    assert session.misses == want_misses


def _session(projects: Path, session_id: str, day: str, prompts: int, cwd: str = CWD) -> None:
    folder = projects / "-work-garden"
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{**human(f"prompt number {n} about herbs", f"{day}T09:00:00Z"), "cwd": cwd} for n in range(prompts)]
    _write(folder / f"{session_id}.jsonl", lines)
    old = time.time() - 7 * 3600
    os.utime(folder / f"{session_id}.jsonl", (old, old))


SINCE, UNTIL, DAY = date(2026, 12, 1), date(2026, 12, 10), date(2026, 12, 5)


@pytest.mark.parametrize(
    "case",
    [
        "target-reached",
        "same-seed-same-sessions",
        "appends",
        "outside-window",
        "eval-folder-cwd",
        "no-human-prompt",
        "no-projects",
        "one-day",
        "since-after-until",
        "frozen",
        "still-open",
    ],
)
def test_collect(tmp_path: Path, case: str):
    # given
    projects, folder = tmp_path / "projects", tmp_path / "eval"
    if case != "no-projects":
        for n in range(6):
            _session(projects, f"s{n}", "2026-12-05", 3)
        _session(projects, "late", "2026-12-20", 3)
    if case == "eval-folder-cwd":
        _session(projects, "mine", "2026-12-05", 3, cwd=str(folder / "work"))
    if case == "no-human-prompt":
        _write(projects / "-work-garden" / "quiet.jsonl", [tool_use(SEARCH, "t1", {"query": "herbs"})])
    if case == "still-open":
        _session(projects, "open", "2026-12-05", 3)
        os.utime(projects / "-work-garden" / "open.jsonl")
    if case == "frozen":
        folder.mkdir()
        (folder / "grades.frozen").touch()
    since, until = {"since-after-until": (UNTIL, SINCE), "one-day": (DAY, DAY)}.get(case, (SINCE, UNTIL))
    errors = {
        "no-projects": f"collecting prompts: no session folder at {projects}",
        "since-after-until": "collecting prompts: --since 2026-12-10 is after --until 2026-12-01",
        "frozen": "collecting prompts: grades are frozen",
    }

    # when
    if case in errors:
        with pytest.raises(EvalError) as raised:
            collect(folder, projects, since, until)

        # then
        assert str(raised.value) == errors[case]
        return
    target = 100 if case in ("outside-window", "eval-folder-cwd", "no-human-prompt", "one-day", "still-open") else 7
    got = collect(folder, projects, since, until, prompts=target, seed=1)

    # then
    rows = eval_data.read_jsonl(folder / "prompts.jsonl")
    sessions = {r["session_id"] for r in rows}
    if case == "target-reached":
        assert got == (3, 9)
        assert len(sessions) == 3
        assert [r["turn"] for r in rows] == [0, 1, 2] * 3
    elif case == "same-seed-same-sessions":
        collect(tmp_path / "eval2", projects, SINCE, UNTIL, prompts=7, seed=1)
        assert eval_data.read_jsonl(tmp_path / "eval2" / "prompts.jsonl") == rows
    elif case == "appends":
        assert collect(folder, projects, SINCE, UNTIL, prompts=12, seed=1) == (1, 3)
        again = eval_data.read_jsonl(folder / "prompts.jsonl")
        assert again[: len(rows)] == rows
        assert len({r["session_id"] for r in again}) == 4
    elif case == "outside-window":
        assert got == (6, 18)
        assert "late" not in sessions
    elif case == "one-day":
        assert got == (6, 18)
    elif case == "no-human-prompt":
        assert got == (6, 18)
        assert "quiet" not in sessions
    elif case == "still-open":
        assert got == (6, 18)
        assert "open" not in sessions
    else:
        assert "mine" not in sessions
