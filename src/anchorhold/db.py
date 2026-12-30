"""SQLite storage: notes + chunks, contentless FTS5, sqlite-vec vectors.

Single-file DB. SQLite rows are the source of truth; the vec0 table holds
only embeddings keyed by chunk rowid. FTS5 stays in sync via triggers (the
indexer only ever delete+reinserts, so triggers are the safety net).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import struct
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from .skipped_file import SkippedFile

if TYPE_CHECKING:
    from .config import Config

SCHEMA_VERSION = "3"
WAL_WAIT_SECONDS = 5.0
WATCH_WARNING = "watch_warning"
EMBEDDING_DIM = 384
PATH_SEPARATOR = os.sep

_DDL = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY,
  vault TEXT NOT NULL,
  path TEXT NOT NULL,
  title TEXT NOT NULL,
  mtime REAL NOT NULL,
  size INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  tags TEXT NOT NULL DEFAULT '[]',
  aliases TEXT NOT NULL DEFAULT '[]',
  indexed_at REAL NOT NULL,
  UNIQUE(vault, path)
);

CREATE TABLE IF NOT EXISTS skipped(
  vault TEXT NOT NULL,
  path TEXT NOT NULL,
  reason TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime REAL NOT NULL,
  PRIMARY KEY(vault, path)
);

CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY,
  note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  heading_path TEXT NOT NULL DEFAULT '',
  level INTEGER NOT NULL DEFAULT 0,
  start_line INTEGER,
  end_line INTEGER,
  text TEXT NOT NULL,
  token_estimate INTEGER NOT NULL,
  note_title TEXT NOT NULL,
  tags_text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_chunks_note ON chunks(note_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, heading_path, note_title, tags_text,
  content='chunks', content_rowid='id',
  tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text, heading_path, note_title, tags_text)
  VALUES (new.id, new.text, new.heading_path, new.note_title, new.tags_text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text, heading_path, note_title, tags_text)
  VALUES ('delete', old.id, old.text, old.heading_path, old.note_title, old.tags_text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text, heading_path, note_title, tags_text)
  VALUES ('delete', old.id, old.text, old.heading_path, old.note_title, old.tags_text);
  INSERT INTO chunks_fts(rowid, text, heading_path, note_title, tags_text)
  VALUES (new.id, new.text, new.heading_path, new.note_title, new.tags_text);
END;
"""

_VEC_DDL = f"""
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
  embedding float[{EMBEDDING_DIM}] distance_metric=cosine
);
"""


class RebuildError(RuntimeError):
    pass


class Connection(sqlite3.Connection):
    """sqlite3.Connection that can carry the vec-availability flag."""

    has_vec_ext: bool = False


def _use_wal(conn: Connection) -> None:
    deadline = time.monotonic() + WAL_WAIT_SECONDS
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) or time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def connect(db_path: Path) -> Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, factory=Connection)
    conn.row_factory = sqlite3.Row
    _use_wal(conn)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.enable_load_extension(True)
    try:
        import sqlite_vec

        sqlite_vec.load(conn)
        conn.has_vec_ext = True
    except Exception:
        conn.has_vec_ext = False
    finally:
        conn.enable_load_extension(False)

    isolation_level = conn.isolation_level
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _stored_version(conn) not in (None, SCHEMA_VERSION):
            _drop_tables(conn)
        for statement in _statements(_DDL + (_VEC_DDL if conn.has_vec_ext else "")):
            conn.execute(statement)
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', ?) ON CONFLICT(key) DO NOTHING",
            (SCHEMA_VERSION,),
        )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        conn.close()
        raise
    finally:
        conn.isolation_level = isolation_level
    return conn


def _stored_version(conn: sqlite3.Connection) -> str | None:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
        return None
    return get_meta(conn, "schema_version")


def _statements(script: str) -> Iterator[str]:
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""


def _drop_tables(conn: sqlite3.Connection) -> None:
    has_vec_table = conn.execute("SELECT 1 FROM sqlite_master WHERE name='chunks_vec'").fetchone()
    if has_vec_table and not conn.has_vec_ext:
        raise RebuildError("rebuilding index: sqlite-vec did not load, so the old vector table cannot be dropped")
    for table in ["chunks_vec", "chunks_fts", "chunks", "notes", "skipped", "meta"]:
        conn.execute(f"DROP TABLE IF EXISTS {table}")


def has_vec(conn: sqlite3.Connection) -> bool:
    return bool(getattr(conn, "has_vec_ext", False))


def serialize_f32(vector: list[float]) -> bytes:
    return struct.pack(f"{len(vector)}f", *vector)


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def existing_notes(conn: sqlite3.Connection, vault: str) -> dict[str, sqlite3.Row]:
    return {r["path"]: r for r in conn.execute("SELECT * FROM notes WHERE vault=?", (vault,))}


def delete_note(conn: sqlite3.Connection, note_id: int) -> None:
    if has_vec(conn):
        conn.execute(
            "DELETE FROM chunks_vec WHERE rowid IN (SELECT id FROM chunks WHERE note_id=?)",
            (note_id,),
        )
    conn.execute("DELETE FROM notes WHERE id=?", (note_id,))


def upsert_note(
    conn: sqlite3.Connection,
    *,
    vault: str,
    path: str,
    title: str,
    mtime: float,
    size: int,
    content_hash: str,
    tags: list[str],
    aliases: list[str],
    indexed_at: float,
) -> int:
    cur = conn.execute(
        """INSERT INTO notes(vault, path, title, mtime, size, content_hash, tags, aliases, indexed_at)
           VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(vault, path) DO UPDATE SET
             title=excluded.title, mtime=excluded.mtime, size=excluded.size,
             content_hash=excluded.content_hash, tags=excluded.tags,
             aliases=excluded.aliases, indexed_at=excluded.indexed_at
           RETURNING id""",
        (vault, path, title, mtime, size, content_hash, json.dumps(tags), json.dumps(aliases), indexed_at),
    )
    return cur.fetchone()["id"]


def replace_chunks(conn: sqlite3.Connection, note_id: int, rows: list[dict]) -> list[int]:
    """Delete a note's chunks (and vectors) and insert new ones. Returns chunk ids."""
    if has_vec(conn):
        conn.execute(
            "DELETE FROM chunks_vec WHERE rowid IN (SELECT id FROM chunks WHERE note_id=?)",
            (note_id,),
        )
    conn.execute("DELETE FROM chunks WHERE note_id=?", (note_id,))
    ids: list[int] = []
    for r in rows:
        cur = conn.execute(
            """INSERT INTO chunks(note_id, seq, heading_path, level, start_line, end_line,
                                  text, token_estimate, note_title, tags_text)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                note_id,
                r["seq"],
                r["heading_path"],
                r["level"],
                r["start_line"],
                r["end_line"],
                r["text"],
                r["token_estimate"],
                r["note_title"],
                r["tags_text"],
            ),
        )
        ids.append(cur.lastrowid)
    return ids


def insert_embeddings(conn: sqlite3.Connection, ids: list[int], vectors: list[list[float]]) -> None:
    conn.executemany(
        "INSERT INTO chunks_vec(rowid, embedding) VALUES(?, ?)",
        [(i, serialize_f32(v)) for i, v in zip(ids, vectors, strict=True)],
    )


def replace_skipped(conn: sqlite3.Connection, vault: str, files: list[SkippedFile]) -> None:
    conn.execute("DELETE FROM skipped WHERE vault=?", (vault,))
    conn.executemany(
        "INSERT OR REPLACE INTO skipped(vault, path, reason, size, mtime) VALUES(?,?,?,?,?)",
        [(f.vault, f.path, str(f.reason), f.size, f.mtime) for f in files],
    )


def list_skipped(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM skipped ORDER BY vault, path").fetchall()


def unembedded_chunks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT c.id, c.note_title, c.heading_path, c.text FROM chunks c "
        "LEFT JOIN chunks_vec v ON v.rowid = c.id "
        "WHERE v.rowid IS NULL AND trim(c.text) != '' ORDER BY c.id"
    ).fetchall()


def fts_search(
    conn: sqlite3.Connection,
    query: str,
    limit: int,
    vaults: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[sqlite3.Row]:
    match = _fts_query(query)
    if not match:
        return []
    where, params = _note_filter(vaults, tags)
    return conn.execute(
        f"""SELECT c.*, n.vault, n.path, n.tags,
                  bm25(chunks_fts, 1.0, 2.0, 3.0, 2.5) AS score
           FROM chunks_fts f JOIN chunks c ON c.id = f.rowid JOIN notes n ON n.id = c.note_id
           WHERE chunks_fts MATCH ? {where} ORDER BY score LIMIT ?""",
        (match, *params, limit),
    ).fetchall()


def vec_search(
    conn: sqlite3.Connection,
    embedding: list[float],
    limit: int,
    vaults: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[sqlite3.Row]:
    where, params = _note_filter(vaults, tags)
    if where:
        where = f"AND rowid IN (SELECT c.id FROM chunks c JOIN notes n ON n.id = c.note_id WHERE 1 {where})"
    return conn.execute(
        f"""SELECT c.*, n.vault, n.path, n.tags, v.distance AS score
           FROM (SELECT rowid, distance FROM chunks_vec
                 WHERE embedding MATCH ? AND k = ? {where}) v
           JOIN chunks c ON c.id = v.rowid JOIN notes n ON n.id = c.note_id
           ORDER BY v.distance""",
        (serialize_f32(embedding), limit, *params),
    ).fetchall()


def find_section(conn: sqlite3.Connection, vault: str, path: str, heading: str) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT c.*, n.vault, n.path, n.tags, NULL AS score
           FROM chunks c JOIN notes n ON n.id = c.note_id
           WHERE n.vault = ? AND n.path = ? AND c.heading_path = ? ORDER BY c.seq LIMIT 1""",
        (vault, path, heading),
    ).fetchone()


def find_notes(conn: sqlite3.Connection, path: str, vault: str | None = None) -> list[sqlite3.Row]:
    if PATH_SEPARATOR == "\\":
        path = path.replace("\\", "/")
    where, params = _note_filter([vault] if vault else None, None, column="vault")
    exact = conn.execute(f"SELECT * FROM notes WHERE path=? {where} ORDER BY vault", (path, *params)).fetchall()
    if exact:
        return exact
    suffix = "%/" + re.sub(r"([\\%_])", r"\\\1", path)
    return conn.execute(
        f"SELECT * FROM notes WHERE path LIKE ? ESCAPE '\\' {where} ORDER BY vault, path",
        (suffix, *params),
    ).fetchall()


def _note_filter(
    vaults: list[str] | None,
    tags: list[str] | None,
    column: str = "n.vault",
) -> tuple[str, list[str]]:
    where, params = "", []
    if vaults is not None:
        where += f" AND {column} IN ({','.join('?' * len(vaults))})"
        params += vaults
    for tag in tags or []:
        where += " AND EXISTS (SELECT 1 FROM json_each(n.tags) WHERE value = ?)"
        params.append(tag.lower())
    return where, params


def status(conn: sqlite3.Connection) -> dict:
    n = conn.execute("SELECT COUNT(*) c FROM notes").fetchone()["c"]
    c = conn.execute("SELECT COUNT(*) c FROM chunks").fetchone()["c"]
    v = 0
    if has_vec(conn):
        v = conn.execute("SELECT COUNT(*) c FROM chunks_vec").fetchone()["c"]
    return {
        "notes": n,
        "chunks": c,
        "embedded_chunks": v,
        "vector_search": has_vec(conn),
        "schema_version": get_meta(conn, "schema_version"),
        "model": get_meta(conn, "model"),
        "last_index_at": get_meta(conn, "last_index_at"),
        "warnings": json.loads(get_meta(conn, "warnings") or "[]") + _watch_warnings(conn),
    }


def _watch_warnings(conn: sqlite3.Connection) -> list[str]:
    warning = get_meta(conn, WATCH_WARNING)
    return [warning] if warning else []


def vault_status(conn: sqlite3.Connection, config: Config) -> list[dict]:
    notes = dict(conn.execute("SELECT vault, COUNT(*) FROM notes GROUP BY vault").fetchall())
    skipped: dict[str, dict[str, int]] = {}
    for row in conn.execute("SELECT vault, reason, COUNT(*) c FROM skipped GROUP BY vault, reason ORDER BY reason"):
        skipped.setdefault(row["vault"], {})[row["reason"]] = row["c"]
    return [
        {
            "name": v.name,
            "path": str(v.path),
            "exists": v.path.is_dir(),
            "shared": v.shared,
            "recall": v.recall,
            "notes": notes.get(v.name, 0),
            "links": int(get_meta(conn, f"links:{v.name}") or 0),
            "skipped": skipped.get(v.name, {}),
        }
        for v in config.vaults
    ]


def _fts_query(query: str) -> str:
    """Build a safe FTS5 MATCH expression: quoted terms OR-joined (RRF re-ranks)."""
    terms = re.findall(r"[\w/-]+", query)
    return " OR ".join(f'"{t}"' for t in terms)
