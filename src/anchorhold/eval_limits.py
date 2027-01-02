from __future__ import annotations

import math
import time
from sqlite3 import Connection

from . import indexer, writer
from .config import Config
from .embedder import Embedder
from .recall import Recall
from .watcher import Watcher

SPEED_P95_MS = 1500
SPEED_MAX_MS = 3000
MAX_SECTIONS = 3
MAX_TOKENS = 600
CHARS_PER_TOKEN = 4
FRESH_WAIT_S = 60.0
TIMED_OUTCOMES = ("added", "nothing")
SAVED_NOTE = "fresh-saved.md"
SAVED_TEXT = "# Lantern Kites\n\nfold paper lantern kites from rice paper and bamboo strips\n"
SAVED_PROMPT = "fold paper lantern kites from rice paper and bamboo strips"
EDITED_NOTE = "fresh-edited.md"
EDITED_TEXT = "# Brass Polish\n\npolish the brass door knocker with lemon juice and baking soda\n"
EDITED_PROMPT = "polish the brass door knocker with lemon juice and baking soda"


def nearest_rank(values: list[float], share: float) -> float:
    return sorted(values)[math.ceil(share * len(values)) - 1]


def check_rows(rows: list[dict], config: Config, first_ms: float) -> dict:
    return {
        "speed": _speed(rows, first_ms),
        "tokens": _tokens(rows),
        "recall_off": _recall_off(rows, config),
        "xena_vm": _xena_vm(rows),
        "repeats": _repeats(rows),
    }


def passed(limits: dict) -> bool:
    return all(check["pass"] for check in limits.values())


def check_freshness(
    config: Config, conn: Connection, embedder: Embedder, vault: str, wait: float = FRESH_WAIT_S
) -> dict:
    writer.write_note(config, SAVED_NOTE, SAVED_TEXT, mode="overwrite", vault=vault)
    indexer.run(conn, config, embedder=embedder)
    saved = _found(config, conn, embedder, vault, SAVED_NOTE, SAVED_PROMPT, "freshness-saved")
    edited_s = None
    watcher = Watcher(config, embedder)
    watcher.start()
    try:
        deadline = time.monotonic() + wait
        while watcher.runs < 1 and time.monotonic() < deadline:
            time.sleep(0.1)
        if watcher.runs >= 1:
            path = config.vault(vault).path / EDITED_NOTE
            path.write_text(EDITED_TEXT, encoding="utf-8", newline="")
            start = time.monotonic()
            for attempt in range(math.ceil(wait)):
                if _found(config, conn, embedder, vault, EDITED_NOTE, EDITED_PROMPT, f"freshness-edited-{attempt}"):
                    edited_s = round(time.monotonic() - start, 1)
                    break
                time.sleep(1)
    finally:
        watcher.stop()
    return {"saved": saved, "edited_s": edited_s, "pass": saved and edited_s is not None and edited_s <= wait}


def _found(
    config: Config,
    conn: Connection,
    embedder: Embedder,
    vault: str,
    path: str,
    prompt: str,
    session: str,
) -> bool:
    found = Recall(config, embedder).find(conn, prompt, session).found
    return found is not None and any(hit.vault == vault and hit.path == path for hit in found.hits)


def _speed(rows: list[dict], first_ms: float) -> dict:
    times = [row["ms"] for row in rows if row["outcome"] in TIMED_OUTCOMES]
    p95 = nearest_rank(times, 0.95) if times else 0.0
    worst = max(times, default=0.0)
    return {
        "p95_ms": p95,
        "max_ms": worst,
        "first_ms": first_ms,
        "calls": len(times),
        "pass": p95 <= SPEED_P95_MS and worst <= SPEED_MAX_MS,
    }


def _tokens(rows: list[dict]) -> dict:
    over = [
        row["id"] for row in rows if len(row["added"]) > MAX_SECTIONS or row["chars"] // CHARS_PER_TOKEN > MAX_TOKENS
    ]
    return {
        "max_sections": max((len(row["added"]) for row in rows), default=0),
        "max_tokens": max((row["chars"] // CHARS_PER_TOKEN for row in rows), default=0),
        "over": over,
        "pass": not over,
    }


def _recall_off(rows: list[dict], config: Config) -> dict:
    off = {v.name for v in config.vaults if not v.recall}
    added = [_where(row, a) for row in rows for a in row["added"] if a["vault"] in off]
    return {"added": added, "pass": not added}


def _xena_vm(rows: list[dict]) -> dict:
    tagged = [(row, a) for row in rows for a in row["added"] if "xena-vm" in a["tags"]]
    missing = [_where(row, a) for row, a in tagged if not a["tags_shown"]]
    return {"checked": len(tagged), "missing": missing, "pass": not missing}


def _repeats(rows: list[dict]) -> dict:
    seen: dict[str, set[tuple[str, str, str]]] = {}
    repeated = []
    for row in sorted(rows, key=lambda r: (r["session_id"], r["turn"])):
        if row["kind"] == "agent":
            continue
        if row.get("after_compact"):
            seen.pop(row["session_id"], None)
        sections = seen.setdefault(row["session_id"], set())
        for a in row["added"]:
            section = (a["vault"], a["path"], a["heading"])
            if section in sections:
                repeated.append(_where(row, a))
            sections.add(section)
    return {"repeated": repeated, "pass": not repeated}


def _where(row: dict, added: dict) -> dict:
    return {"prompt_id": row["id"], "vault": added["vault"], "path": added["path"], "heading": added["heading"]}
