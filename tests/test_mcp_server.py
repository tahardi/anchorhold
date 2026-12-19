from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from anchorhold import cli, indexer, mcp_server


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
        (None, "# Release Steps  (plain.md)\n# Release Steps\n\nplain body\n"),
        ("Release Steps", "# Release Steps  (plain.md)\n# Release Steps\n\nplain body"),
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
    args = argparse.Namespace(path=vm_note, heading=heading, json=False)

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
    args = argparse.Namespace(path="plain.md", heading="Release Steps", json=False)

    # when
    code = cli._cmd_get(indexed, config, args)

    # then
    assert code == 0
    assert capsys.readouterr().out == "# Release Steps  (plain.md)\n# Release Steps\n\nplain body"


def test_cmd_get_json_keeps_leading_section(indexed, vm_note: str, vm_marker: str, config, capsys):
    # given
    args = argparse.Namespace(path=vm_note, heading="Release Steps", json=True)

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
    assert got == f"note not found (or ambiguous suffix): {vm_note}"


def test_cmd_get_missing_file(indexed, vault: Path, vm_note: str, config, capsys):
    # given
    (vault / vm_note).unlink()
    args = argparse.Namespace(path=vm_note, heading=None, json=False)

    # when
    code = cli._cmd_get(indexed, config, args)

    # then
    assert code == 1
    assert capsys.readouterr().err == f"note not found (or ambiguous suffix): {vm_note}\n"


def test_anchorhold_recall_reply():
    # given
    prompt = 'say "hi"\nthen stop'

    # when
    got = json.loads(mcp_server.anchorhold_recall(prompt, "session-1"))

    # then
    assert got["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert mcp_server.RECALL_TEST_PHRASE in got["hookSpecificOutput"]["additionalContext"]
    assert json.dumps(prompt) in got["hookSpecificOutput"]["additionalContext"]


def test_anchorhold_recall_reset():
    # given
    session_id = "session-1"

    # when
    got = mcp_server.anchorhold_recall_reset(session_id)

    # then
    assert json.loads(got) == {}
