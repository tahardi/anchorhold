from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import pytest

from anchorhold import cli, indexer, mcp_server, recall_log
from anchorhold import config as config_mod
from anchorhold import db as db_mod
from anchorhold.vault_config import VaultConfig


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
    monkeypatch.setattr(recall_log, "LOG_DIR", tmp_path / "logs")
    return config


def _recall(prompt: str, session_id: str = "session-1") -> dict:
    got = asyncio.run(mcp_server.mcp.call_tool("anchorhold_recall", {"prompt": prompt, "session_id": session_id}))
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


@pytest.mark.parametrize(
    "setup, want_err",
    [
        pytest.param(_no_match, "", id="no-match"),
        pytest.param(_disabled, "", id="recall-disabled"),
        pytest.param(_not_ready, "", id="model-not-ready"),
        pytest.param(_config_error, "recalling notes: reading config: config.toml: line 2\n", id="config-error"),
        pytest.param(_search_raises, "recalling notes: RuntimeError\n", id="search-raises"),
    ],
)
def test_anchorhold_recall(recall_server, embedder, monkeypatch, capsys, setup, want_err: str):
    # given
    prompt = setup(monkeypatch, recall_server, embedder)

    # when
    got = _recall(prompt)

    # then
    assert got == {}
    assert capsys.readouterr().err == want_err
    assert not recall_log.LOG_DIR.exists()


@pytest.mark.parametrize("notice", [True, False])
def test_anchorhold_recall_match(recall_server, notice: bool):
    # given
    recall_server.recall_notice = notice

    # when
    got = _recall(PROMPT)

    # then
    reply = got["hookSpecificOutput"]
    assert reply["hookEventName"] == "UserPromptSubmit"
    assert "[personal:tomatoes.md > Tomatoes]\nprune tomato plants" in reply["additionalContext"]
    assert got.get("systemMessage") == ("anchorhold: added tomatoes.md > Tomatoes" if notice else None)
    logs = list(recall_log.LOG_DIR.glob("recall-*.jsonl"))
    assert len(logs) == 1
    lines = [json.loads(line) for line in logs[0].read_text(encoding="utf-8").splitlines()]
    assert [(line["session_id"], line["path"], line["heading"]) for line in lines] == [
        ("session-1", "tomatoes.md", "Tomatoes")
    ]
    assert "tomato plants" not in logs[0].read_text(encoding="utf-8")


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


def test_main_prunes_recall_logs(monkeypatch: pytest.MonkeyPatch):
    # given
    calls: list[str] = []
    monkeypatch.setattr(recall_log, "prune", lambda: calls.append("prune"))
    monkeypatch.setattr(mcp_server.mcp, "run", lambda: calls.append("run"))

    # when
    mcp_server.main()

    # then
    assert calls == ["prune", "run"]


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
