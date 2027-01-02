from __future__ import annotations

import time
from sqlite3 import Connection

from .config import Config
from .embedder import Embedder
from .recall import Attempt, Found, Recall, query_words
from .recall_query import first_sentence

WARM_UP = "warming up the model before the test"


def replay(conn: Connection, config: Config, embedder: Embedder, prompts: list[dict]) -> tuple[list[dict], float]:
    start = time.perf_counter()
    Recall(config, embedder).find(conn, WARM_UP, "eval-warm-up")
    first_ms = round((time.perf_counter() - start) * 1000, 1)
    rows = []
    recalls: dict[str, Recall] = {}
    for prompt in sorted(prompts, key=lambda p: (p["session_id"], p["turn"])):
        recall = recalls.setdefault(prompt["session_id"], Recall(config, embedder))
        rows.append(_replay_prompt(conn, config, recall, prompt))
    return rows, first_ms


def _replay_prompt(conn: Connection, config: Config, recall: Recall, prompt: dict) -> dict:
    session_id, text = prompt["session_id"], prompt["prompt"]
    if prompt.get("after_compact"):
        recall.reset(session_id)
    start = time.perf_counter()
    if prompt["kind"] != "agent":
        attempt = recall.find(conn, text, session_id)
    elif not config.recall_agents:
        attempt = Attempt("disabled", None, [], query_words(text))
    else:
        description = prompt.get("description")
        extra = (("description", description),) if description else ()
        attempt = recall.find(
            conn,
            text,
            session_id,
            agent=prompt.get("agent") or "general-purpose",
            extra=(*extra, ("first_sentence", first_sentence(text))),
        )
    ms = round((time.perf_counter() - start) * 1000, 1)
    added = _added(attempt.found) if attempt.found else []
    return {
        "id": prompt["id"],
        "session_id": session_id,
        "turn": prompt["turn"],
        "kind": prompt["kind"],
        "cwd": prompt.get("cwd"),
        "after_compact": bool(prompt.get("after_compact")),
        "outcome": attempt.outcome,
        "ms": ms,
        "chars": sum(entry["chars"] for entry in added),
        "added": added,
    }


def _added(found: Found) -> list[dict]:
    entries = []
    for hit, cut, block in zip(found.hits, found.cut, _blocks(found), strict=True):
        lines = block.split("\n", 2)
        entries.append(
            {
                "vault": hit.vault,
                "path": hit.path,
                "heading": hit.heading,
                "similarity": hit.similarity,
                "text": hit.text,
                "chars": len(block),
                "cut": cut,
                "tags": hit.tags,
                "tags_shown": bool(hit.tags) and lines[1:2] == [f"tags: {', '.join(hit.tags)}"],
            }
        )
    return entries


def _blocks(found: Found) -> list[str]:
    starts = []
    at = 0
    for hit in found.hits:
        at = found.context.index(f"[{hit.label()}]\n", at)
        starts.append(at)
        at += 1
    ends = [start - 2 for start in starts[1:]] + [len(found.context)]
    return [found.context[start:end] for start, end in zip(starts, ends, strict=True)]
