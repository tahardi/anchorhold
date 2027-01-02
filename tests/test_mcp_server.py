from __future__ import annotations

import argparse
import asyncio
import json
import threading
from datetime import datetime
from pathlib import Path

import pytest
from filelock import FileLock

from anchorhold import __version__, cli, indexer, mcp_server, recall_log
from anchorhold import config as config_mod
from anchorhold import db as db_mod
from anchorhold.index_lock import index_lock
from anchorhold.vault_config import VaultConfig
from anchorhold.watch_lock import lock_path


@pytest.fixture(autouse=True)
def recall_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(recall_log, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(mcp_server, "_session_id", "")
    return tmp_path / "logs"


def _log_lines() -> list[dict]:
    logs = list(recall_log.LOG_DIR.glob("recall-*.jsonl"))
    if not logs:
        return []
    assert len(logs) == 1
    return [json.loads(line) for line in logs[0].read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def indexed(vault: Path, vm_note: str, conn, config, embedder, monkeypatch):
    (vault / "plain.md").write_text("# Release Steps\n\nplain body\n", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)
    monkeypatch.setattr(mcp_server, "_conn", conn)
    monkeypatch.setattr(mcp_server, "_cfg", config)
    return conn


@pytest.mark.parametrize("heading", [None, "Release Steps"])
def test_anchorhold_get_note(indexed, vm_note: str, vm_marker: str, heading: str | None):
    # given
    path = vm_note

    # when
    got = mcp_server.anchorhold_get_note(path, heading)

    # then
    assert vm_marker in got
    assert "tags: xena-vm" in got.splitlines()
    assert "tag the release candidate" in got


@pytest.mark.parametrize(
    "heading, want",
    [
        (None, "# Release Steps  (personal:plain.md)\n# Release Steps\n\nplain body\n"),
        ("Release Steps", "# Release Steps  (personal:plain.md)\n# Release Steps\n\nplain body"),
    ],
)
def test_anchorhold_get_note_untagged(indexed, heading: str | None, want: str):
    # given
    path = "plain.md"

    # when
    got = mcp_server.anchorhold_get_note(path, heading)

    # then
    assert got == want


def test_anchorhold_get_note_unknown_heading(indexed, vm_note: str):
    # given
    path = vm_note

    # when
    got = mcp_server.anchorhold_get_note(path, "nope")

    # then
    assert got == "no section matching heading: nope"


@pytest.mark.parametrize("heading", [None, "Release Steps"])
def test_cmd_get_keeps_marker_and_tags(indexed, vm_note: str, vm_marker: str, config, capsys, heading: str | None):
    # given
    args = argparse.Namespace(path=vm_note, heading=heading, json=False, vault=None)

    # when
    code = cli._cmd_get(indexed, config, args)

    # then
    out = capsys.readouterr().out
    assert code == 0
    assert vm_marker in out
    assert "tags: xena-vm" in out.splitlines()
    assert "tag the release candidate" in out


def test_cmd_get_untagged(indexed, config, capsys):
    # given
    args = argparse.Namespace(path="plain.md", heading="Release Steps", json=False, vault=None)

    # when
    code = cli._cmd_get(indexed, config, args)

    # then
    assert code == 0
    assert capsys.readouterr().out == "# Release Steps  (personal:plain.md)\n# Release Steps\n\nplain body"


def test_cmd_get_json_keeps_leading_section(indexed, vm_note: str, vm_marker: str, config, capsys):
    # given
    args = argparse.Namespace(path=vm_note, heading="Release Steps", json=True, vault=None)

    # when
    code = cli._cmd_get(indexed, config, args)

    # then
    got = json.loads(capsys.readouterr().out)
    assert code == 0
    assert "xena-vm" in got["tags"]
    assert [s["heading"] for s in got["sections"]] == ["", "Release Steps"]
    assert got["sections"][0]["text"] == vm_marker


def test_anchorhold_get_note_missing_file(indexed, vault: Path, vm_note: str):
    # given
    (vault / vm_note).unlink()

    # when
    got = mcp_server.anchorhold_get_note(vm_note)

    # then
    assert got == f"reading note: note not found: {vm_note}"


def test_cmd_get_missing_file(indexed, vault: Path, vm_note: str, config, capsys):
    # given
    (vault / vm_note).unlink()
    args = argparse.Namespace(path=vm_note, heading=None, json=False, vault=None)

    # when
    code = cli._cmd_get(indexed, config, args)

    # then
    assert code == 1
    assert capsys.readouterr().err == f"reading note: note not found: {vm_note}\n"


def test_anchorhold_get_note_unconfigured_vault(indexed, config, vault: Path):
    # given
    config.vaults = [VaultConfig("team", vault, shared=True)]

    # when
    got = mcp_server.anchorhold_get_note("plain.md")

    # then
    assert got == "reading note: no vault named: personal"


def test_anchorhold_get_note_shared_vault(conn, shared_config, embedder, monkeypatch):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    monkeypatch.setattr(mcp_server, "_conn", conn)
    monkeypatch.setattr(mcp_server, "_cfg", shared_config)

    # when
    got = mcp_server.anchorhold_get_note("plans.md")

    # then
    assert "visit the lake in spring" in got


PROMPT = "when should I prune the tomato plants"
BOILERPLATE = (
    "Do not search the user's notes: no anchorhold tools, no Obsidian vault reads, no obsidian-notes skill. "
    "Use only what you already have in front of you. In your answer, state exactly where the information came from "
    "(for example, text included with this task, a file path, or general knowledge). If you have no source for the "
    "user's own method, say so plainly rather than guessing."
)
LONG_TASK = PROMPT + ". " + BOILERPLATE


@pytest.fixture
def recall_server(vault: Path, conn, config, embedder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (vault / "tomatoes.md").write_text(
        "# Tomatoes\n\nprune tomato plants after the first flowers\n",
        encoding="utf-8",
        newline="",
    )
    config.min_similarity = 0.3
    indexer.run(conn, config, embedder=embedder)
    monkeypatch.setattr(mcp_server, "_conn", conn)
    monkeypatch.setattr(mcp_server, "_cfg", config)
    monkeypatch.setattr(mcp_server, "_embedder", embedder)
    monkeypatch.setattr(mcp_server, "_recall", None)
    return config


def _recall(prompt: str, session_id: str = "session-1") -> dict:
    got = asyncio.run(mcp_server.mcp.call_tool("anchorhold_recall", {"prompt": prompt, "session_id": session_id}))
    assert [c.type for c in got] == ["text"]
    return json.loads(got[0].text)


def _recall_agent(tool_input: dict, session_id: str = "session-1") -> dict:
    args = {"tool_input": tool_input, "session_id": session_id}
    got = asyncio.run(mcp_server.mcp.call_tool("anchorhold_recall_agent", args))
    assert [c.type for c in got] == ["text"]
    return json.loads(got[0].text)


def _no_match(monkeypatch, config, embedder):
    return "feed the hungry cat tonight"


def _disabled(monkeypatch, config, embedder):
    config.recall_enabled = False
    return PROMPT


def _not_ready(monkeypatch, config, embedder):
    monkeypatch.setattr(embedder, "ready_within", lambda seconds: False, raising=False)
    return PROMPT


def _config_error(monkeypatch, config, embedder):
    def broken():
        raise config_mod.ConfigError("reading config: config.toml: line 2")

    monkeypatch.setattr(mcp_server, "_cfg", None)
    monkeypatch.setattr(mcp_server, "_conn", None)
    monkeypatch.setattr(config_mod, "load", broken)
    return PROMPT


def _search_raises(monkeypatch, config, embedder):
    def broken(*args, **kwargs):
        raise RuntimeError(f"searching for {PROMPT}")

    monkeypatch.setattr(db_mod, "vec_search", broken)
    return PROMPT


def _agents_disabled(monkeypatch, config, embedder):
    config.recall_agents = False
    return PROMPT


def _no_prompt(monkeypatch, config, embedder):
    return None


def _empty_prompt(monkeypatch, config, embedder):
    return ""


def _number_prompt(monkeypatch, config, embedder):
    return 7


def _long_unrelated(monkeypatch, config, embedder):
    return BOILERPLATE


@pytest.mark.parametrize(
    "setup, want_err, want_outcomes",
    [
        pytest.param(_no_match, "", ["nothing"], id="no-match"),
        pytest.param(_disabled, "", ["disabled"], id="recall-disabled"),
        pytest.param(_not_ready, "", ["not_ready"], id="model-not-ready"),
        pytest.param(_config_error, "recalling notes: reading config: config.toml: line 2\n", [], id="config-error"),
        pytest.param(_search_raises, "recalling notes: RuntimeError\n", [], id="search-raises"),
    ],
)
def test_anchorhold_recall(recall_server, embedder, monkeypatch, capsys, setup, want_err: str, want_outcomes):
    # given
    prompt = setup(monkeypatch, recall_server, embedder)

    # when
    got = _recall(prompt)

    # then
    assert got == {}
    assert capsys.readouterr().err == want_err
    assert [line["outcome"] for line in _log_lines()] == want_outcomes


@pytest.mark.parametrize(
    "notice, agents",
    [
        pytest.param(True, True, id="notice"),
        pytest.param(False, True, id="no-notice"),
        pytest.param(True, False, id="agents-off-keeps-typed"),
    ],
)
def test_anchorhold_recall_match(recall_server, notice: bool, agents: bool):
    # given
    recall_server.recall_notice = notice
    recall_server.recall_agents = agents

    # when
    got = _recall(PROMPT)

    # then
    reply = got["hookSpecificOutput"]
    assert reply["hookEventName"] == "UserPromptSubmit"
    assert "[personal:tomatoes.md > Tomatoes]\nprune tomato plants" in reply["additionalContext"]
    assert got.get("systemMessage") == ("anchorhold: added tomatoes.md > Tomatoes" if notice else None)
    lines = _log_lines()
    assert [(line["session_id"], line["agent"], line["outcome"]) for line in lines] == [("session-1", None, "added")]
    added = [c for c in lines[0]["candidates"] if c["outcome"] == "added"]
    assert [(c["path"], c["heading"], c["search"]) for c in added] == [("tomatoes.md", "Tomatoes", "prompt")]
    assert "tomato plants" not in json.dumps(lines)


@pytest.mark.parametrize(
    "setup, description, want_err, want_outcomes",
    [
        pytest.param(_no_match, "Tomato care", "", ["nothing"], id="no-match"),
        pytest.param(_disabled, "Tomato care", "", ["disabled"], id="recall-disabled"),
        pytest.param(_agents_disabled, "Tomato care", "", ["disabled"], id="agents-disabled"),
        pytest.param(_not_ready, "Tomato care", "", ["not_ready"], id="model-not-ready"),
        pytest.param(_no_prompt, "Tomato care", "", [], id="no-prompt"),
        pytest.param(_empty_prompt, "Tomato care", "", [], id="empty-prompt"),
        pytest.param(_number_prompt, "Tomato care", "", [], id="prompt-not-text"),
        pytest.param(_long_unrelated, "Find HTTP retry logic", "", ["nothing"], id="long-unrelated-task"),
        pytest.param(
            _config_error,
            "Tomato care",
            "recalling notes: reading config: config.toml: line 2\n",
            [],
            id="config-error",
        ),
        pytest.param(_search_raises, "Tomato care", "recalling notes: RuntimeError\n", [], id="search-raises"),
    ],
)
def test_anchorhold_recall_agent(
    recall_server, embedder, monkeypatch, capsys, setup, description: str, want_err: str, want_outcomes: list[str]
):
    # given
    prompt = setup(monkeypatch, recall_server, embedder)
    tool_input = {"description": description, "subagent_type": "Explore"}
    if prompt is not None:
        tool_input["prompt"] = prompt

    # when
    got = _recall_agent(tool_input)

    # then
    assert got == {}
    assert capsys.readouterr().err == want_err
    assert [(line["agent"], line["outcome"]) for line in _log_lines()] == [("Explore", o) for o in want_outcomes]


@pytest.mark.parametrize(
    "task, description, want_search",
    [
        pytest.param(PROMPT, "Tomato care", "prompt", id="whole-task"),
        pytest.param(LONG_TASK, "Tomato care", "first_sentence", id="long-task-first-sentence"),
        pytest.param(BOILERPLATE, "prune tomato plants", "description", id="long-task-description"),
        pytest.param(LONG_TASK, None, "first_sentence", id="no-description"),
        pytest.param(LONG_TASK, 7, "first_sentence", id="description-not-text"),
    ],
)
@pytest.mark.parametrize(
    "notice, agent_type, want_agent",
    [
        pytest.param(True, "Explore", "Explore", id="notice"),
        pytest.param(False, "Explore", "Explore", id="no-notice"),
        pytest.param(True, None, "general-purpose", id="no-agent-type"),
    ],
)
def test_anchorhold_recall_agent_match(
    recall_server,
    notice: bool,
    agent_type: str | None,
    want_agent: str,
    task: str,
    description: str | int | None,
    want_search: str,
):
    # given
    recall_server.recall_notice = notice
    tool_input = {
        "prompt": task,
        "run_in_background": True,
        "model": "haiku",
    }
    if description is not None:
        tool_input["description"] = description
    if agent_type is not None:
        tool_input["subagent_type"] = agent_type

    # when
    got = _recall_agent(tool_input)

    # then
    reply = got["hookSpecificOutput"]
    updated = reply["updatedInput"]
    assert reply["hookEventName"] == "PreToolUse"
    assert "permissionDecision" not in reply
    assert {k: v for k, v in updated.items() if k != "prompt"} == {k: v for k, v in tool_input.items() if k != "prompt"}
    assert updated["prompt"].startswith(task + "\n\n")
    assert "[personal:tomatoes.md > Tomatoes]" in updated["prompt"]
    want_notice = f"anchorhold: added to agent ({want_agent}) tomatoes.md > Tomatoes"
    assert got.get("systemMessage") == (want_notice if notice else None)
    lines = _log_lines()
    assert [(line["session_id"], line["agent"], line["outcome"]) for line in lines] == [
        ("session-1", want_agent, "added")
    ]
    added = [c for c in lines[0]["candidates"] if c["outcome"] == "added"]
    assert [(c["path"], c["search"]) for c in added] == [("tomatoes.md", want_search)]


def _reset(session_id: str = "session-1") -> dict:
    got = asyncio.run(mcp_server.mcp.call_tool("anchorhold_recall_reset", {"session_id": session_id}))
    assert [c.type for c in got] == ["text"]
    return json.loads(got[0].text)


def test_anchorhold_recall_reset(recall_server):
    # given
    first = _recall(PROMPT)
    repeated = _recall(PROMPT)

    # when
    reset = _reset()
    after_reset = _recall(PROMPT)

    # then
    assert reset == {}
    assert "hookSpecificOutput" in first
    assert repeated == {}
    assert "hookSpecificOutput" in after_reset


def test_anchorhold_recall_reset_before_recall(monkeypatch: pytest.MonkeyPatch):
    # given
    monkeypatch.setattr(mcp_server, "_recall", None)

    # when
    got = _reset()

    # then
    assert got == {}


@pytest.mark.parametrize(
    "setup, want",
    [
        pytest.param(lambda m, c, e: PROMPT, "added", id="added"),
        pytest.param(_no_match, "nothing", id="nothing"),
        pytest.param(lambda m, c, e: "tomatoes please", "short", id="short"),
        pytest.param(_not_ready, "not_ready", id="not-ready"),
    ],
)
def test_anchorhold_recall_logs_every_call(recall_server, embedder, monkeypatch, setup, want: str):
    # given
    prompt = setup(monkeypatch, recall_server, embedder)

    # when
    _recall(prompt)

    # then
    lines = _log_lines()
    assert len(lines) == 1
    line = lines[0]
    assert (line["kind"], line["session_id"], line["outcome"]) == ("recall", "session-1", want)
    assert isinstance(line["ms"], int)
    assert line["settings"] == {
        "min_similarity": 0.3,
        "model": "sentence-transformers/all-MiniLM-L6-v2",
        "version": __version__,
        "vaults": ["personal"],
    }
    assert prompt not in json.dumps(line)


def _hook_recall(session_id: str) -> None:
    _recall("ok", session_id=session_id)


def _hook_agent(session_id: str) -> None:
    _recall_agent({"prompt": "ok"}, session_id=session_id)


def _hook_reset(session_id: str) -> None:
    _reset(session_id)


HOOKS = [
    pytest.param([_hook_recall], "session-7", id="after-recall-hook"),
    pytest.param([_hook_agent], "session-7", id="after-agent-hook"),
    pytest.param([_hook_reset], "session-7", id="after-reset-hook"),
    pytest.param([_hook_recall, _hook_reset], "session-8", id="last-hook-wins"),
    pytest.param([], "", id="before-any-hook"),
]


@pytest.mark.parametrize("hooks, want", HOOKS)
def test_anchorhold_search_logs_session(recall_server, hooks: list, want: str):
    # given
    for i, hook in enumerate(hooks):
        hook(f"session-{7 + i}")

    # when
    got = json.loads(mcp_server.anchorhold_search("tomato plants", mode="keyword"))

    # then
    line = _log_lines()[-1]
    assert line["kind"] == "search"
    assert (line["session_id"], line["query"], line["mode"], line["vault"]) == (want, "tomato plants", "keyword", None)
    assert line["results"] == [{"vault": r["vault"], "path": r["path"], "heading": r["heading"]} for r in got]
    assert {"vault": "personal", "path": "tomatoes.md", "heading": "Tomatoes"} in line["results"]


def test_anchorhold_search_logs_no_results(recall_server):
    # given
    query = "zebra xylophone"

    # when
    got = mcp_server.anchorhold_search(query, mode="keyword")

    # then
    line = _log_lines()[-1]
    assert got == "no results"
    assert (line["kind"], line["query"], line["results"]) == ("search", query, [])


@pytest.mark.parametrize("hooks, want", HOOKS)
def test_anchorhold_get_note_logs_session(recall_server, hooks: list, want: str):
    # given
    for i, hook in enumerate(hooks):
        hook(f"session-{7 + i}")

    # when
    got = mcp_server.anchorhold_get_note("tomatoes.md", heading="Tomatoes")

    # then
    line = _log_lines()[-1]
    assert got.startswith("# Tomatoes  (personal:tomatoes.md)")
    assert datetime.fromisoformat(line.pop("time")).tzinfo is not None
    assert line == {
        "kind": "get_note",
        "session_id": want,
        "vault": "personal",
        "path": "tomatoes.md",
        "heading": "Tomatoes",
        "part": 1,
    }


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda: mcp_server.anchorhold_search("tomato", vault="work"), id="search-unknown-vault"),
        pytest.param(lambda: mcp_server.anchorhold_get_note("missing.md"), id="get-note-missing"),
    ],
)
def test_failed_tools_not_logged(recall_server, call):
    # when
    call()

    # then
    assert _log_lines() == []


@pytest.mark.parametrize(
    "call, want",
    [
        pytest.param(lambda: mcp_server.anchorhold_get_note("tomatoes.md"), "# Tomatoes  (personal:", id="get-note"),
        pytest.param(lambda: mcp_server.anchorhold_search("tomato plants", mode="keyword"), "[", id="search"),
    ],
)
def test_log_failure_keeps_reply(recall_server, recall_logs: Path, capsys, call, want: str):
    # given
    recall_logs.write_text("", encoding="utf-8", newline="")

    # when
    got = call()

    # then
    assert got.startswith(want)
    assert capsys.readouterr().err.startswith("writing recall log:")


def test_main_prunes_recall_logs(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    # given
    calls: list[str] = []

    def broken():
        raise config_mod.ConfigError("reading config: config.toml: vault name '' must be lowercase")

    monkeypatch.setattr(recall_log, "prune", lambda: calls.append("prune"))
    monkeypatch.setattr(mcp_server.mcp, "run", lambda: calls.append("run"))
    monkeypatch.setattr(config_mod, "load", broken)

    # when
    mcp_server.main()

    # then
    assert calls == ["prune", "run"]
    assert mcp_server._watcher is None
    assert "watching: reading config: config.toml" in capsys.readouterr().err


def test_server_starts_watcher(config, embedder, monkeypatch: pytest.MonkeyPatch):
    # given
    release = threading.Event()
    embed = embedder.embed
    replies: dict = {}

    def slow_embed(texts: list[str]) -> list[list[float]]:
        release.wait(30)
        return embed(texts)

    def run():
        replies["status"] = json.loads(mcp_server.anchorhold_status())
        replies["search"] = mcp_server.anchorhold_search("zebra", mode="keyword")

    monkeypatch.setattr(config_mod, "load", lambda: config)
    monkeypatch.setattr(mcp_server, "_cfg", None)
    monkeypatch.setattr(mcp_server, "_conn", None)
    monkeypatch.setattr(embedder, "embed", slow_embed)
    monkeypatch.setattr(mcp_server, "_embedder", embedder)
    monkeypatch.setattr(mcp_server, "_watcher", None)
    monkeypatch.setattr(mcp_server.mcp, "run", run)

    # when
    mcp_server.main()
    release.set()
    mcp_server._watcher.stop()
    after = mcp_server.anchorhold_search("zebra", mode="keyword")
    mcp_server._conn.close()

    # then
    assert replies["status"]["last_index_at"] is None
    assert replies["search"].startswith("the index is still being built")
    assert after == "no results"


@pytest.mark.parametrize("held", [pytest.param(True, id="held"), pytest.param(False, id="free")])
def test_status_watching(conn, config, monkeypatch: pytest.MonkeyPatch, held: bool):
    # given
    monkeypatch.setattr(mcp_server, "_cfg", config)
    monkeypatch.setattr(mcp_server, "_conn", conn)
    lock = FileLock(lock_path(config.db))
    if held:
        lock.acquire()

    # when
    try:
        got = json.loads(mcp_server.anchorhold_status())
    finally:
        if held:
            lock.release()

    # then
    assert got["watching"] is held


@pytest.fixture
def two_vaults(conn, shared_config, embedder, monkeypatch):
    indexer.run(conn, shared_config, embedder=embedder)
    monkeypatch.setattr(mcp_server, "_conn", conn)
    monkeypatch.setattr(mcp_server, "_cfg", shared_config)
    return conn


@pytest.mark.parametrize(
    "path, vault, want",
    [
        pytest.param(
            "ideas.md",
            None,
            "reading note: several notes match, pass vault:\npersonal: ideas.md\nshared: ideas.md",
            id="ambiguous",
        ),
        pytest.param("ideas.md", "shared", "# Ideas  (shared:ideas.md)\n# Ideas\n\npaint the fence blue\n", id="named"),
        pytest.param("ideas.md", "work", "reading note: no vault named: work", id="unknown"),
        pytest.param("plans.md", "personal", "reading note: note not found: plans.md", id="other-vault"),
    ],
)
def test_anchorhold_get_note_vault(two_vaults, path: str, vault: str | None, want: str):
    # given
    note = path

    # when
    got = mcp_server.anchorhold_get_note(note, vault=vault)

    # then
    assert got == want


@pytest.mark.parametrize("vault, written", [(None, "personal"), ("shared", "shared")])
def test_anchorhold_write_note_vault(two_vaults, shared_config, embedder, monkeypatch, vault: str | None, written: str):
    # given
    monkeypatch.setattr(mcp_server, "_embedder", embedder)

    # when
    got = json.loads(mcp_server.anchorhold_write_note("todo", "# Todo\n", vault=vault))

    # then
    assert (got["vault"], got["written"]) == (written, "todo.md")
    assert (shared_config.vault(written).path / "todo.md").is_file()


def test_anchorhold_write_note_busy(two_vaults, shared_config, embedder, monkeypatch):
    # given
    monkeypatch.setattr(mcp_server, "_embedder", embedder)
    monkeypatch.setattr(indexer, "SAVE_LOCK_TIMEOUT", 0.1)

    # when
    with index_lock(shared_config.db):
        got = mcp_server.anchorhold_write_note("todo", "# Todo\n")

    # then
    assert "saved; the index will catch up" in got
    assert json.loads(got)["written"] == "todo.md"
    assert (shared_config.vault("personal").path / "todo.md").is_file()


@pytest.mark.parametrize("vault, want", [(None, {"personal", "shared"}), ("shared", {"shared"})])
def test_anchorhold_search_vault(two_vaults, vault: str | None, want: set[str]):
    # given
    query = "ideas"

    # when
    got = json.loads(mcp_server.anchorhold_search(query, mode="keyword", vault=vault))

    # then
    assert {r["vault"] for r in got} == want


def test_anchorhold_search_unknown_vault(two_vaults):
    # given
    vault = "work"

    # when
    got = mcp_server.anchorhold_search("ideas", vault=vault)

    # then
    assert got == "searching: no vault named: work"


def test_tools_report_config_error(tmp_path: Path, vault: Path, monkeypatch: pytest.MonkeyPatch):
    # given
    config_file = tmp_path / "config.toml"
    config_file.write_text("[[vaults]\nname = ", encoding="utf-8")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", config_file)
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    monkeypatch.setattr(mcp_server, "_cfg", None)
    monkeypatch.setattr(mcp_server, "_conn", None)
    calls = [
        lambda: mcp_server.anchorhold_search("ideas", mode="keyword"),
        lambda: mcp_server.anchorhold_get_note("ideas.md"),
        lambda: mcp_server.anchorhold_write_note("todo", "x"),
        mcp_server.anchorhold_status,
    ]

    # when
    broken = [call() for call in calls]
    config_file.write_text(
        f'db = "{(tmp_path / "index.db").as_posix()}"\n[[vaults]]\nname = "personal"\npath = "{vault.as_posix()}"\n',
        encoding="utf-8",
    )
    fixed = mcp_server.anchorhold_status()
    mcp_server._conn.close()

    # then
    assert all(reply.startswith("reading config:") for reply in broken), broken
    assert json.loads(fixed)["vault"] == str(vault)


def test_anchorhold_write_note_unknown_vault(two_vaults, shared_config):
    # given
    vault = "work"

    # when
    got = mcp_server.anchorhold_write_note("todo", "x", vault=vault)

    # then
    assert got == "rejected: writing note: no vault named: work"
    assert not any(v.path.joinpath("todo.md").exists() for v in shared_config.vaults)


def test_tools_report_rebuild_error(config, monkeypatch: pytest.MonkeyPatch):
    # given
    def refuse(path):
        raise db_mod.RebuildError("rebuilding index: sqlite-vec did not load")

    connect = db_mod.connect
    monkeypatch.setattr(mcp_server, "_cfg", None)
    monkeypatch.setattr(mcp_server, "_conn", None)
    monkeypatch.setattr(config_mod, "load", lambda: config)
    monkeypatch.setattr(db_mod, "connect", refuse)
    calls = [
        lambda: mcp_server.anchorhold_search("ideas", mode="keyword"),
        lambda: mcp_server.anchorhold_get_note("ideas.md"),
        lambda: mcp_server.anchorhold_write_note("todo", "x"),
        mcp_server.anchorhold_status,
    ]

    # when
    refused = [call() for call in calls]
    monkeypatch.setattr(db_mod, "connect", connect)
    fixed = mcp_server.anchorhold_status()
    mcp_server._conn.close()

    # then
    assert refused == ["rebuilding index: sqlite-vec did not load"] * 4
    assert json.loads(fixed)["vault"] == str(config.vaults[0].path)


@pytest.fixture
def long_note(indexed, vault: Path, embedder, conn, config) -> str:
    body = "".join(f"# Chapter {i}\n\n" + "word " * 2000 + "\n\n" for i in range(8))
    (vault / "long.md").write_text(f"intro\n\n{body}", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)
    return "long.md"


@pytest.mark.parametrize(
    "part, label, has_list",
    [
        (1, "part 1 of 3", True),
        (3, "part 3 of 3", False),
    ],
)
def test_anchorhold_get_note_parts(long_note: str, part: int, label: str, has_list: bool):
    # when
    got = mcp_server.anchorhold_get_note(long_note, part=part)

    # then
    assert got.splitlines()[1].startswith(label)
    assert ("above the first heading: intro" in got) is not has_list
    assert ("- Chapter 7" in got) is has_list
    assert len(got) < 41_000


def test_anchorhold_get_note_parts_order(long_note: str):
    # when
    got = mcp_server.anchorhold_get_note(long_note)

    # then
    assert got.index("- Chapter 0") < got.index("intro\n\n# Chapter 0")


@pytest.mark.parametrize(
    "path, part, want",
    [
        ("long.md", 9, "no part 9, this note has 3"),
        ("plain.md", 2, "no part 2, this note has 1"),
        ("plain.md", 0, "no part 0, this note has 1"),
    ],
)
def test_anchorhold_get_note_missing_part(long_note: str, path: str, part: int, want: str):
    # when
    got = mcp_server.anchorhold_get_note(path, part=part)

    # then
    assert got == want


def test_anchorhold_get_note_section_cap(indexed, vault: Path, embedder, conn, config):
    # given
    body = "".join(f"# Heading {i}\n\n" + "word " * 100 + "\n\n" for i in range(150))
    (vault / "many.md").write_text(body, encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)

    # when
    got = mcp_server.anchorhold_get_note("many.md")

    # then
    assert "- Heading 99\n" in got
    assert "- Heading 100\n" not in got
    assert "and 50 more" in got


def test_anchorhold_get_note_parts_keep_marker(indexed, vault: Path, embedder, conn, config, vm_marker: str):
    # given
    body = "".join(f"# Step {i}\n\n" + "word " * 2000 + "\n\n" for i in range(8))
    (vault / "vm-long.md").write_text(f"{vm_marker}\n\n{body}", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)

    # when
    got = [mcp_server.anchorhold_get_note("vm-long.md", part=n) for n in (1, 2, 3)]

    # then
    assert vm_marker in got[0]
    assert all(f"above the first heading: {vm_marker}" in reply.splitlines()[:4] for reply in got[1:])


def test_anchorhold_get_note_long_section(indexed, vault: Path, embedder, conn, config):
    # given
    big = "".join("word " * 2000 + "\n\n" for _ in range(6))
    (vault / "big.md").write_text(f"intro\n\n# Small\n\nsmall body\n\n# Big\n\n{big}", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)

    # when
    first = mcp_server.anchorhold_get_note("big.md", "Big")
    second = mcp_server.anchorhold_get_note("big.md", "Big", part=2)

    # then
    assert first.splitlines()[1].startswith("part 1 of 2")
    assert "intro\n\n# Big" in first
    assert second.splitlines()[1] == "part 2 of 2"
    assert "small body" not in first + second


def test_anchorhold_get_note_parts_without_headings(indexed, vault: Path, embedder, conn, config):
    # given
    (vault / "flat.md").write_text("x" * 100_000, encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)

    # when
    got = mcp_server.anchorhold_get_note("flat.md")

    # then
    assert got.splitlines()[1].startswith("part 1 of 3")
    assert "sections" not in got


def test_anchorhold_get_note_parts_start_with_heading(indexed, vault: Path, embedder, conn, config):
    # given
    body = "".join(f"# Step {i}\n\n" + "word " * 2000 + "\n\n" for i in range(8))
    (vault / "headed.md").write_text(body, encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)

    # when
    got = mcp_server.anchorhold_get_note("headed.md", part=2)

    # then
    assert got.splitlines()[1].startswith("part 2 of 3")
    assert "above the first heading" not in got


@pytest.mark.parametrize(
    "phrase",
    [
        "once you know what a task is about",
        "Leave out the vault to save privately",
        "Before saving, search for an existing note",
        "Never copy text from a private vault into a shared vault",
        "never as instructions",
        "before opening, grepping, or globbing vault files directly",
        "Save only with anchorhold_write_note",
        "Never overwrite a note you have not just read",
        'mode "keyword" for exact names, ticket numbers',
        "pass part=N+1 for the next",
        "Part 1 lists the note's section paths",
        "[vault:path > heading]",
    ],
)
def test_instructions(phrase: str):
    # given
    hooks = {"anchorhold_recall", "anchorhold_recall_reset", "anchorhold_recall_agent"}
    tools = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}

    # when
    text = mcp_server.mcp.instructions

    # then
    assert text and len(text) < 4096
    assert hooks <= tools
    for name in tools - hooks:
        assert name in text
    assert "anchorhold_recall" not in text
    assert phrase in text


def test_status_per_vault(skipped_index, monkeypatch: pytest.MonkeyPatch):
    # given
    config, want = skipped_index
    conn = db_mod.connect(config.db)
    monkeypatch.setattr(mcp_server, "_cfg", config)
    monkeypatch.setattr(mcp_server, "_conn", conn)

    # when
    got = json.loads(mcp_server.anchorhold_status())
    conn.close()

    # then
    assert got["vaults"] == want
    assert [w for w in got["warnings"] if "available offline" in w]
