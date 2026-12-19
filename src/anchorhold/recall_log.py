from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import DEFAULT_DB
from .recall import Hit

LOG_DIR = DEFAULT_DB.parent
KEEP_DAYS = 30
LOG_NAME = re.compile(r"recall-(\d{4}-\d{2}-\d{2})\.jsonl")


def write(
    session_id: str,
    hits: Iterable[Hit],
    agent: str | None = None,
    folder: Path | None = None,
    now: datetime | None = None,
) -> None:
    folder = folder or LOG_DIR
    now = now or datetime.now().astimezone()
    time = now.isoformat(timespec="seconds")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"recall-{now:%Y-%m-%d}.jsonl").open("a", encoding="utf-8", newline="") as f:
            for hit in hits:
                line = {
                    "time": time,
                    "session_id": session_id,
                    "vault": hit.vault,
                    "path": hit.path,
                    "heading": hit.heading,
                    "similarity": round(hit.similarity, 4),
                    "agent": agent,
                    "search": hit.search,
                }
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
