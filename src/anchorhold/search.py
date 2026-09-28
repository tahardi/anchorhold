"""Hybrid search: FTS5 BM25 + vector KNN merged with reciprocal rank fusion."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from sqlite3 import Connection, Row

from . import db
from .embedder import Embedder

RRF_K = 60
CANDIDATES = 50
SNIPPET_CHARS = 200


@dataclass
class Result:
    path: str
    title: str
    heading_path: str
    chunk_id: int
    score: float
    snippet: str
    token_estimate: int
    tags: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "title": self.title,
            "heading": self.heading_path,
            "score": round(self.score, 4),
            "snippet": self.snippet,
            "token_estimate": self.token_estimate,
            "tags": self.tags,
            "matched_by": self.sources,
        }


def search(
    conn: Connection,
    query: str,
    *,
    limit: int = 8,
    mode: str = "hybrid",  # hybrid | keyword | semantic
    tags: list[str] | None = None,
    collapse: bool = True,
    embedder: Embedder | None = None,
) -> list[Result]:
    ranked: dict[int, float] = {}
    rows: dict[int, Row] = {}
    sources: dict[int, list[str]] = {}

    semantic_wanted = mode in ("hybrid", "semantic") and db.has_vec(conn)
    keyword_wanted = mode in ("hybrid", "keyword")

    if keyword_wanted:
        for rank, row in enumerate(db.fts_search(conn, query, CANDIDATES)):
            cid = row["id"]
            ranked[cid] = ranked.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
            rows[cid] = row
            sources.setdefault(cid, []).append("keyword")

    if semantic_wanted:
        emb = (embedder or Embedder()).embed_one(query)
        for rank, row in enumerate(db.vec_search(conn, emb, CANDIDATES)):
            cid = row["id"]
            ranked[cid] = ranked.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
            rows[cid] = row
            sources.setdefault(cid, []).append("semantic")

    results: list[Result] = []
    for cid, score in sorted(ranked.items(), key=lambda kv: -kv[1]):
        row = rows[cid]
        note_tags = json.loads(row["tags"])
        if tags and not all(t.lower() in note_tags for t in tags):
            continue
        text = row["text"].strip().replace("\n", " ")
        results.append(
            Result(
                path=row["path"],
                title=row["note_title"],
                heading_path=row["heading_path"],
                chunk_id=cid,
                score=score,
                snippet=text[:SNIPPET_CHARS] + ("…" if len(text) > SNIPPET_CHARS else ""),
                token_estimate=row["token_estimate"],
                tags=note_tags,
                sources=sources[cid],
            )
        )

    if collapse:
        best: dict[str, Result] = {}
        for r in results:
            if r.path not in best:
                best[r.path] = r
        results = list(best.values())

    return results[:limit]
