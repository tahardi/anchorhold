"""Incremental vault indexing.

Each configured vault is indexed in turn. Diff strategy: skip notes whose
mtime+size match the DB; re-hash the rest (hash-equal means only the mtime is
refreshed); changed notes are re-chunked and saved in one transaction each;
paths absent from a vault that still has files are deleted, unless a folder
could not be read, in which case nothing is deleted. Conflicted copies and
online-only files are recorded as skipped and never opened; an indexed note
that becomes online-only keeps its entry. A missing or emptied vault keeps its
notes, and a vault dropped from the config loses them.
Every chunk still missing a vector is embedded at the end of each run, so a run
that failed or stopped early is repaired by the next one. Embedding failures
degrade to FTS-only indexing.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from sqlite3 import Connection, Row

from . import chunker, db, vault
from .config import Config
from .embedder import Embedder
from .index_lock import index_lock
from .skipped_file import SkippedFile, SkipReason
from .vault_config import VaultConfig

SAVE_LOCK_TIMEOUT = 5.0


@dataclass
class IndexStats:
    added: int = 0
    updated: int = 0
    deleted: int = 0
    unchanged: int = 0
    chunks: int = 0
    embedded: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.deleted or self.embedded)


def run(
    conn: Connection,
    config: Config,
    *,
    full: bool = False,
    embedder: Embedder | None = None,
    lock_timeout: float = -1,
) -> IndexStats:
    with index_lock(config.db, lock_timeout):
        return _run(conn, config, full, embedder)


def _run(conn: Connection, config: Config, full: bool, embedder: Embedder | None) -> IndexStats:
    stats = IndexStats()
    if not config.vaults:
        stats.warnings.append("indexing: no vaults configured; nothing to index")
        return _save_warnings(conn, stats)

    embedder = embedder or Embedder()
    stored_model = db.get_meta(conn, "model")
    if stored_model and stored_model != embedder.model_name and not full:
        stats.warnings.append(f"embedding model changed ({stored_model} -> {embedder.model_name}); run `index --full`")
        return _save_warnings(conn, stats)

    if full:
        conn.execute("DELETE FROM notes")
        if db.has_vec(conn):
            conn.execute("DELETE FROM chunks_vec")
        conn.commit()

    _remove_unconfigured(conn, config, stats)
    for vault_config in config.vaults:
        _index_vault(conn, vault_config, config.exclude, stats)

    if db.has_vec(conn):
        try:
            _embed_missing(conn, embedder, stats)
        except Exception as e:
            stats.warnings.append(f"embedding skipped ({type(e).__name__}: {e}); keyword search still fresh")
    else:
        stats.warnings.append("sqlite-vec unavailable; semantic search disabled")

    db.set_meta(conn, "model", embedder.model_name)
    db.set_meta(conn, "last_index_at", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    return _save_warnings(conn, stats)


def _save_warnings(conn: Connection, stats: IndexStats) -> IndexStats:
    db.set_meta(conn, "warnings", json.dumps(stats.warnings))
    conn.commit()
    return stats


def _remove_unconfigured(conn: Connection, config: Config, stats: IndexStats) -> None:
    names = [v.name for v in config.vaults]
    placeholders = ",".join("?" * len(names))
    with conn:
        conn.execute(f"DELETE FROM skipped WHERE vault NOT IN ({placeholders})", names)
    rows = conn.execute(f"SELECT id FROM notes WHERE vault NOT IN ({placeholders})", names).fetchall()
    for row in rows:
        with conn:
            db.delete_note(conn, row["id"])
        stats.deleted += 1


def _index_vault(
    conn: Connection,
    vault_config: VaultConfig,
    exclude: list[str],
    stats: IndexStats,
) -> None:
    existing = db.existing_notes(conn, vault_config.name)
    if not vault_config.path.is_dir():
        stats.warnings.append(_unavailable(vault_config, f"vault not found: {vault_config.path}", existing))
        return
    scan = vault.scan(vault_config, exclude)
    if not scan.notes and not scan.skipped and scan.complete and existing:
        stats.warnings.append(_unavailable(vault_config, f"vault is empty: {vault_config.path}", existing))
        return
    with conn:
        db.replace_skipped(conn, vault_config.name, scan.skipped + _unread_skips(conn, vault_config, scan.unreadable))
        if scan.complete:
            db.set_meta(conn, f"links:{vault_config.name}", str(scan.links))
    online_only = [s.path for s in scan.skipped if s.reason is SkipReason.ONLINE_ONLY]
    if online_only and vault_config.shared:
        files = (
            "1 file is online-only, so search may miss it"
            if len(online_only) == 1
            else f"{len(online_only)} files are online-only, so search may miss them"
        )
        stats.warnings.append(
            f"indexing {vault_config.name}: {files} or show old text; mark {vault_config.path} as available offline"
        )
    seen = set(online_only)

    for nf in scan.notes:
        seen.add(nf.path)
        row = existing.get(nf.path)
        if row and row["mtime"] == nf.mtime and row["size"] == nf.size:
            stats.unchanged += 1
            continue

        parsed = vault.parse(nf)
        if row and row["content_hash"] == parsed.content_hash:
            conn.execute("UPDATE notes SET mtime=?, size=? WHERE id=?", (nf.mtime, nf.size, row["id"]))
            conn.commit()
            stats.unchanged += 1
            continue

        chunks = chunker.chunk(parsed.text)
        tags_text = " ".join(parsed.tags)
        rows = [
            {
                "seq": c.seq,
                "heading_path": c.heading_path,
                "level": c.level,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "text": c.text,
                "token_estimate": len(c.text) // 4,
                "note_title": parsed.title,
                "tags_text": tags_text,
            }
            for c in chunks
        ]
        with conn:
            note_id = db.upsert_note(
                conn,
                vault=nf.vault,
                path=nf.path,
                title=parsed.title,
                mtime=nf.mtime,
                size=nf.size,
                content_hash=parsed.content_hash,
                tags=parsed.tags,
                aliases=parsed.aliases,
                indexed_at=time.time(),
            )
            db.replace_chunks(conn, note_id, rows)
        stats.chunks += len(chunks)
        stats.updated += 1 if row else 0
        stats.added += 0 if row else 1

    if not scan.complete:
        stats.warnings.append(
            f"indexing {vault_config.name}: could not read {', '.join(scan.unreadable)}; no notes were removed this run"
        )
        return
    for path, row in existing.items():
        if path not in seen:
            with conn:
                db.delete_note(conn, row["id"])
            stats.deleted += 1


def _unread_skips(conn: Connection, vault_config: VaultConfig, unreadable: list[str]) -> list[SkippedFile]:
    if str(vault_config.path) in unreadable:
        unreadable = [""]
    return [
        SkippedFile(r["vault"], r["path"], SkipReason(r["reason"]), r["size"], r["mtime"])
        for r in db.list_skipped(conn)
        if r["vault"] == vault_config.name
        and any(not u or r["path"] == u or r["path"].startswith(f"{u}/") for u in unreadable)
    ]


def _unavailable(vault_config: VaultConfig, problem: str, existing: dict[str, Row]) -> str:
    if existing:
        return f"indexing {vault_config.name}: {problem}; keeping its {len(existing)} notes"
    return f"indexing {vault_config.name}: {problem}; its notes return when the folder does"


def _embed_missing(conn: Connection, embedder: Embedder, stats: IndexStats) -> None:
    missing = db.unembedded_chunks(conn)
    for i in range(0, len(missing), 512):
        batch = missing[i : i + 512]
        vectors = embedder.embed([_embedding_text(r) for r in batch])
        with conn:
            db.insert_embeddings(conn, [r["id"] for r in batch], vectors)
        stats.embedded += len(batch)
        print(f"  embedded {min(i + 512, len(missing))}/{len(missing)} chunks", file=sys.stderr)


def _embedding_text(row: Row) -> str:
    prefix = f"{row['note_title']} > {row['heading_path']}" if row["heading_path"] else row["note_title"]
    return f"{prefix}\n{row['text']}"
