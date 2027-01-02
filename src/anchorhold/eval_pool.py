from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import db
from .embedder import Embedder
from .eval_data import EvalError, append_jsonl, check_open, frozen_config, read_jsonl
from .recall import CANDIDATES, INTRO, MAX_CHARS, Hit
from .recall_query import first_sentence, recall_query

SIMILAR = 8
KEYWORD = 4
EXCERPT_SECTIONS = 3


def build_pool(folder: Path, embedder: Embedder | None = None) -> tuple[int, int]:
    check_open(folder, "pooling sections")
    prompts = read_jsonl(folder / "prompts.jsonl")
    if not prompts:
        raise EvalError("pooling sections: no prompts.jsonl; run anchorhold eval collect")
    config = frozen_config(folder)
    vaults = [v.name for v in config.vaults if v.recall]
    pooled = {row["prompt_id"] for row in read_jsonl(folder / "pool.jsonl")}
    misses: dict[tuple[str, int], list[dict]] = {}
    for miss in read_jsonl(folder / "possible_misses.jsonl"):
        misses.setdefault((miss["session_id"], miss["turn"]), []).append(miss)
    embedder = embedder or Embedder()
    conn = db.connect(config.db)
    added_prompts = added_pairs = 0
    try:
        for prompt in prompts:
            if prompt["id"] in pooled:
                continue
            rows = _pool_prompt(conn, embedder, prompt, vaults, misses.get((prompt["session_id"], prompt["turn"]), []))
            if rows:
                append_jsonl(folder / "pool.jsonl", rows)
                added_prompts += 1
                added_pairs += len(rows)
    finally:
        conn.close()
    return added_prompts, added_pairs


def excerpt_chars(hit: Hit) -> int:
    # ponytail: mirrors recall._context's cut; recompute if _context changes before the pool is frozen
    budget = (MAX_CHARS - len(INTRO)) // EXCERPT_SECTIONS - 2
    tags = f"tags: {', '.join(hit.tags)}\n" if hit.tags else ""
    header = len(f"[{hit.label()}]\n{tags}")
    if header + len(hit.text) <= budget:
        return len(hit.text)
    return max(0, budget - 1 - header)


def _pool_prompt(
    conn: sqlite3.Connection,
    embedder: Embedder,
    prompt: dict,
    vaults: list[str],
    misses: list[dict],
) -> list[dict]:
    texts = [prompt["prompt"]]
    if prompt.get("kind") == "agent":
        texts += [prompt.get("description") or "", first_sentence(prompt["prompt"])]
    queries = list(dict.fromkeys(q for q in map(recall_query, texts) if q is not None))
    if not queries or not vaults:
        return []
    similar: dict[tuple[str, str, str], tuple[float, sqlite3.Row]] = {}
    for query in queries:
        for row in db.vec_search(conn, embedder.embed_one(query), CANDIDATES, vaults):
            section = (row["vault"], row["path"], row["heading_path"])
            if section not in similar or row["score"] < similar[section][0]:
                similar[section] = (row["score"], row)
    by_similarity = dict(sorted(similar.items(), key=lambda item: item[1][0])[:SIMILAR])
    by_keyword: dict[tuple[str, str, str], sqlite3.Row] = {}
    prompt_query = recall_query(prompt["prompt"])
    for row in db.fts_search(conn, prompt_query, CANDIDATES, vaults) if prompt_query else []:
        section = (row["vault"], row["path"], row["heading_path"])
        if len(by_keyword) < KEYWORD and section not in by_keyword:
            by_keyword[section] = row
    rows: dict[tuple[str, str, str], dict] = {}
    for section, (_, row) in by_similarity.items():
        rows[section] = _pair(prompt, row, "both" if section in by_keyword else "similarity")
    for section, row in by_keyword.items():
        rows.setdefault(section, _pair(prompt, row, "keyword"))
    for miss in misses:
        section = (miss["vault"], miss["path"], miss["heading"])
        if section in rows or miss["vault"] not in vaults:
            continue
        row = db.find_section(conn, *section)
        if row is not None:
            rows[section] = _pair(prompt, row, "miss")
    return list(rows.values())


def _pair(prompt: dict, row: sqlite3.Row, source: str) -> dict:
    hit = Hit(row["vault"], row["path"], row["heading_path"], json.loads(row["tags"]), row["text"].strip(), 0.0)
    return {
        "prompt_id": prompt["id"],
        "vault": hit.vault,
        "path": hit.path,
        "heading": hit.heading,
        "text": hit.text,
        "from": source,
        "excerpt_chars": excerpt_chars(hit),
    }
