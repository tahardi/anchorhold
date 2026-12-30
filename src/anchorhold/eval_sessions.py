from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .eval_data import EvalError, append_jsonl, check_open, read_jsonl
from .recall_query import recall_query

COMMAND_NAME = re.compile(r"<command-name>(.*?)</command-name>", re.S)
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
SEARCH_SUFFIX = "__anchorhold_search"
GET_NOTE_SUFFIX = "__anchorhold_get_note"
QUIET_SECONDS = 6 * 3600


@dataclass(frozen=True)
class Session:
    session_id: str
    started: date | None
    cwds: set[str]
    prompts: list[dict]
    misses: list[dict]


def read_session(path: Path) -> Session:
    session_id = path.stem
    started: date | None = None
    cwds: set[str] = set()
    prompts: list[dict] = []
    misses: list[dict] = []
    seen_tools: set[str] = set()
    searches: dict[str, int] = {}
    agent_turns: dict[str, int] = {}
    compacted = False

    def add_prompt(prompt: str, cwd: str | None, kind: str | None, agent=None, description=None) -> None:
        nonlocal compacted
        turn = len(prompts)
        prompts.append(
            {
                "id": f"{session_id}:{turn}",
                "session_id": session_id,
                "turn": turn,
                "kind": kind,
                "cwd": cwd,
                "prompt": prompt,
                "agent": agent,
                "description": description,
                "after_compact": compacted,
            }
        )
        compacted = False

    for line in _lines(path):
        cwd = line.get("cwd") if isinstance(line.get("cwd"), str) else None
        if cwd:
            cwds.add(cwd)
        if line.get("type") == "system" and line.get("subtype") == "compact_boundary":
            compacted = True
            continue
        content = _content(line)
        if line.get("type") == "user" and _is_human(line, content):
            if started is None:
                started = _day(line.get("timestamp"))
            text = _prompt_text(content)
            add_prompt(text, cwd, None if recall_query(text) is not None else "follow_up")
            continue
        if not isinstance(content, list) or not prompts:
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                if block.get("id") in seen_tools:
                    continue
                seen_tools.add(block.get("id"))
                tool_input = block.get("input") or {}
                if block.get("name") == "Agent" and line.get("type") == "assistant" and not line.get("isSidechain"):
                    if isinstance(tool_input.get("prompt"), str) and tool_input["prompt"]:
                        agent_turns[block.get("id")] = len(prompts)
                        add_prompt(
                            tool_input["prompt"],
                            cwd,
                            "agent",
                            agent=str(tool_input.get("subagent_type") or "general-purpose"),
                            description=tool_input.get("description") or None,
                        )
                    continue
            misses += [_miss(session_id, *found) for found in _tool_misses(block, searches, len(prompts) - 1)]

    for found in _subagent_misses(path.with_suffix("") / "subagents", agent_turns):
        misses.append(_miss(session_id, *found))
    return Session(session_id, started, cwds, prompts, misses)


def collect(
    folder: Path,
    projects: Path,
    since: date,
    until: date,
    prompts: int = 300,
    seed: int = 0,
) -> tuple[int, int]:
    check_open(folder, "collecting prompts")
    if since > until:
        raise EvalError(f"collecting prompts: --since {since} is after --until {until}")
    if not projects.is_dir():
        raise EvalError(f"collecting prompts: no session folder at {projects}")
    have = read_jsonl(folder / "prompts.jsonl")
    done = {row["session_id"] for row in have}
    eval_folder = folder.resolve()
    sessions = []
    for path in sorted(projects.glob("*/*.jsonl")):
        if path.stem in done or time.time() - path.stat().st_mtime < QUIET_SECONDS:
            continue
        session = read_session(path)
        if session.started is None or not since <= session.started <= until:
            continue
        if any(Path(cwd).resolve().is_relative_to(eval_folder) for cwd in session.cwds):
            continue
        sessions.append(session)
    sessions.sort(key=lambda s: s.session_id)
    random.Random(seed).shuffle(sessions)
    count, added_sessions, added_prompts = len(have), 0, 0
    for session in sessions:
        if count >= prompts:
            break
        append_jsonl(folder / "prompts.jsonl", session.prompts)
        append_jsonl(folder / "possible_misses.jsonl", session.misses)
        count += len(session.prompts)
        added_sessions += 1
        added_prompts += len(session.prompts)
    return added_sessions, added_prompts


def _lines(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8", errors="replace") as f:
        for raw in f:
            try:
                line = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(line, dict):
                yield line


def _content(line: dict) -> object:
    message = line.get("message")
    return message.get("content") if isinstance(message, dict) else None


def _is_human(line: dict, content: object) -> bool:
    origin = line.get("origin")
    return (
        isinstance(origin, dict)
        and origin.get("kind") == "human"
        and not line.get("isSidechain")
        and not line.get("isMeta")
        and isinstance(content, str)
    )


def _prompt_text(text: str) -> str:
    name = COMMAND_NAME.search(text)
    if not name:
        return text
    args = COMMAND_ARGS.search(text)
    command = "/" + name.group(1).strip().lstrip("/")
    rest = args.group(1).strip() if args else ""
    return f"{command} {rest}" if rest else command


def _day(timestamp: object) -> date | None:
    if not isinstance(timestamp, str):
        return None
    try:
        return datetime.fromisoformat(timestamp).astimezone().date()
    except ValueError:
        return None


def _search_hits(content: object) -> list[dict]:
    if isinstance(content, list):
        content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
    try:
        hits = json.loads(content) if isinstance(content, str) else content
        if isinstance(hits, dict):
            hits = hits.get("result")
        if isinstance(hits, str):
            hits = json.loads(hits)
    except json.JSONDecodeError:
        return []
    return [h for h in hits if isinstance(h, dict)] if isinstance(hits, list) else []


def _miss(session_id: str, turn: int, tool: str, hit: dict) -> dict:
    return {
        "session_id": session_id,
        "turn": turn,
        "tool": tool,
        "vault": hit.get("vault"),
        "path": hit.get("path"),
        "heading": hit.get("heading"),
    }


def _tool_misses(block: dict, searches: dict[str, int], turn: int) -> list[tuple[int, str, dict]]:
    if block.get("type") == "tool_result" and block.get("tool_use_id") in searches:
        found = searches.pop(block["tool_use_id"])
        return [(found, "search", hit) for hit in _search_hits(block.get("content"))]
    if block.get("type") != "tool_use":
        return []
    name, tool_input = str(block.get("name", "")), block.get("input") or {}
    if name.endswith(SEARCH_SUFFIX):
        searches[block.get("id")] = turn
    elif name.endswith(GET_NOTE_SUFFIX) and isinstance(tool_input, dict) and tool_input.get("heading"):
        return [(turn, "get_note", tool_input)]
    return []


def _subagent_misses(folder: Path, agent_turns: dict[str, int]) -> Iterator[tuple[int, str, dict]]:
    for meta in sorted(folder.glob("agent-*.meta.json")):
        try:
            tool_use_id = json.loads(meta.read_text(encoding="utf-8")).get("toolUseId")
        except (OSError, json.JSONDecodeError, AttributeError):
            continue
        transcript = meta.with_name(meta.name.removesuffix(".meta.json") + ".jsonl")
        if tool_use_id not in agent_turns or not transcript.is_file():
            continue
        searches: dict[str, int] = {}
        seen: set[str] = set()
        for line in _lines(transcript):
            content = _content(line)
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict) or (block.get("type") == "tool_use" and block.get("id") in seen):
                    continue
                seen.add(block.get("id"))
                yield from _tool_misses(block, searches, agent_turns[tool_use_id])
