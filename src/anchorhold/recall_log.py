from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import DEFAULT_DB
from .recall import Attempt

LOG_DIR = DEFAULT_DB.parent
KEEP_DAYS = 30
LOG_NAME = re.compile(r"recall-(\d{4}-\d{2}-\d{2})\.jsonl")


def write_recall(
    session_id: str,
    attempt: Attempt,
    settings: dict,
    ms: int,
    agent: str | None = None,
    folder: Path | None = None,
    now: datetime | None = None,
) -> None:
    found = attempt.found
    line = {
        "kind": "recall",
        "session_id": session_id,
        "agent": agent,
        "outcome": attempt.outcome,
        "query_words": attempt.query_words,
        "ms": ms,
        "settings": settings,
        "candidates": [
            {
                "vault": c.vault,
                "path": c.path,
                "heading": c.heading,
                "similarity": round(c.similarity, 4),
                "search": c.search,
                "outcome": c.outcome,
            }
            for c in attempt.candidates
        ],
        "added_chars": len(found.context) if found else 0,
        "cut": found.cut if found else [],
    }
    _append(folder, now, line)


def write_search(
    session_id: str,
    query: str,
    mode: str,
    vault: str | None,
    results: list[dict],
    folder: Path | None = None,
    now: datetime | None = None,
) -> None:
    line = {
        "kind": "search",
        "session_id": session_id,
        "query": query,
        "mode": mode,
        "vault": vault,
        "results": results,
    }
    _append(folder, now, line)


def write_get_note(
    session_id: str,
    vault: str | None,
    path: str,
    heading: str | None,
    part: int,
    folder: Path | None = None,
    now: datetime | None = None,
) -> None:
    line = {
        "kind": "get_note",
        "session_id": session_id,
        "vault": vault,
        "path": path,
        "heading": heading,
        "part": part,
    }
    _append(folder, now, line)


def _append(folder: Path | None, now: datetime | None, line: dict) -> None:
    folder = folder or LOG_DIR
    now = now or datetime.now().astimezone()
    line = {"kind": line["kind"], "time": now.isoformat(timespec="seconds"), **line}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"recall-{now:%Y-%m-%d}.jsonl").open("a", encoding="utf-8", newline="") as f:
            f.write(json.dumps(line) + "\n")
    except OSError as e:
        print(f"writing recall log: {e}", file=sys.stderr)


def prune(folder: Path | None = None, today: date | None = None) -> None:
    folder = folder or LOG_DIR
    cutoff = (today or date.today()) - timedelta(days=KEEP_DAYS)
    for path in sorted(folder.glob("recall-*.jsonl")):
        if not _older(path.name, cutoff):
            continue
        try:
            path.unlink()
        except OSError as e:
            print(f"deleting recall log: {path}: {e}", file=sys.stderr)


def _older(name: str, cutoff: date) -> bool:
    found = LOG_NAME.fullmatch(name)
    try:
        return found is not None and date.fromisoformat(found.group(1)) < cutoff
    except ValueError:
        return False
