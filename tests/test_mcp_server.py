from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import pytest

from anchorhold import cli, indexer, mcp_server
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


@pytest.mark.parametrize(
    "prompt, want",
    [
        ('say "hi"\nthen stop', json.dumps('say "hi"\nthen stop')),
        ("x" * 100_000, json.dumps("x" * 1_000)),
    ],
)
def test_anchorhold_recall_reply(prompt: str, want: str):
    # given
    args = {"prompt": prompt, "session_id": "session-1"}

    # when
    got = asyncio.run(mcp_server.mcp.call_tool("anchorhold_recall", args))

    # then
    assert [c.type for c in got] == ["text"]
    reply = json.loads(got[0].text)["hookSpecificOutput"]
    assert reply["hookEventName"] == "UserPromptSubmit"
    assert mcp_server.RECALL_TEST_PHRASE in reply["additionalContext"]
    assert reply["additionalContext"].endswith(f"received this prompt: {want}")


def test_anchorhold_recall_reset():
    # given
    args = {"session_id": "session-1"}

    # when
    got = asyncio.run(mcp_server.mcp.call_tool("anchorhold_recall_reset", args))

    # then
    assert [c.type for c in got] == ["text"]
    assert json.loads(got[0].text) == {}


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


@pytest.mark.parametrize(
    "heading, want",
    [
        ("Page 1", ["", "Page 1"]),
        ("Pag", ["", "Page 1", "Page 10"]),
        (None, ["", "Page 1", "Page 10"]),
    ],
)
def test_cmd_get_json_heading_match(indexed, vault: Path, embedder, conn, config, capsys, heading, want):
    # given
    (vault / "pages.md").write_text("intro\n\n# Page 1\n\none\n\n# Page 10\n\nten\n", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)
    args = argparse.Namespace(path="pages.md", heading=heading, json=True, vault=None)

    # when
    code = cli._cmd_get(conn, config, args)

    # then
    got = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [s["heading"] for s in got["sections"]] == want


def test_anchorhold_get_note_parts_keep_marker(indexed, vault: Path, embedder, conn, config, vm_marker: str):
    # given
    body = "".join(f"# Step {i}\n\n" + "word " * 2000 + "\n\n" for i in range(8))
    (vault / "vm-long.md").write_text(f"{vm_marker}\n\n{body}", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)

    # when
    got = [mcp_server.anchorhold_get_note("vm-long.md", part=n) for n in (1, 2, 3)]

    # then
    assert all(vm_marker in reply for reply in got)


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
