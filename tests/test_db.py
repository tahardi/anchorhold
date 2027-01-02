import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest
import sqlite_vec

from anchorhold import db, indexer
from anchorhold.skipped_file import SkippedFile, SkipReason


def test_connect_loads_sqlite_vec(tmp_path):
    with closing(db.connect(tmp_path / "index.db")) as conn:
        assert db.has_vec(conn)


FOUND = "projects/docker-setup.md"


@pytest.mark.parametrize(
    "separator, query, expected_path",
    [
        pytest.param("\\", "projects\\docker-setup.md", FOUND, id="windows-backslash"),
        pytest.param("\\", "projects/docker-setup.md", FOUND, id="windows-slash"),
        pytest.param("/", "projects\\docker-setup.md", None, id="posix-keeps-backslash"),
    ],
)
def test_find_notes_backslash(
    monkeypatch: pytest.MonkeyPatch,
    conn,
    config,
    embedder,
    separator: str,
    query: str,
    expected_path: str | None,
) -> None:
    # given
    monkeypatch.setattr(db, "PATH_SEPARATOR", separator)
    indexer.run(conn, config, embedder=embedder)

    # when
    rows = db.find_notes(conn, query)

    # then
    assert [r["path"] for r in rows] == ([expected_path] if expected_path else [])


V1_DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE notes(
  id INTEGER PRIMARY KEY,
  path TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  mtime REAL NOT NULL,
  size INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  tags TEXT NOT NULL DEFAULT '[]',
  aliases TEXT NOT NULL DEFAULT '[]',
  indexed_at REAL NOT NULL
);
CREATE TABLE chunks(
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
CREATE VIRTUAL TABLE chunks_fts USING fts5(
  text, heading_path, note_title, tags_text,
  content='chunks', content_rowid='id',
  tokenize='porter unicode61'
);
CREATE VIRTUAL TABLE chunks_vec USING vec0(embedding float[384] distance_metric=cosine);
INSERT INTO meta(key, value) VALUES('schema_version', '1');
INSERT INTO notes(path, title, mtime, size, content_hash, indexed_at) VALUES('old.md', 'Old', 0, 0, 'x', 0);
INSERT INTO chunks(note_id, seq, text, token_estimate, note_title) VALUES(1, 0, 'stale lighthouse text', 4, 'Old');
INSERT INTO chunks_fts(rowid, text, heading_path, note_title, tags_text)
  VALUES(1, 'stale lighthouse text', '', 'Old', '');
"""


def _make_old_index(path, version: str = "1") -> None:
    with closing(sqlite3.connect(path)) as old:
        old.enable_load_extension(True)
        sqlite_vec.load(old)
        old.executescript(V1_DDL)
        old.execute("UPDATE meta SET value=? WHERE key='schema_version'", (version,))
        old.execute("INSERT INTO chunks_vec(rowid, embedding) VALUES(1, ?)", (db.serialize_f32([0.1] * 384),))
        old.commit()


def _add_note(conn, path: str, vault: str = "personal") -> None:
    with conn:
        db.upsert_note(
            conn,
            vault=vault,
            path=path,
            title="New",
            mtime=0.0,
            size=0,
            content_hash="y",
            tags=[],
            aliases=[],
            indexed_at=0.0,
        )


@pytest.mark.parametrize("old_version", ["1", "2", "999"])
def test_connect_rebuilds_old_schema(tmp_path, old_version: str):
    # given
    path = tmp_path / "index.db"
    _make_old_index(path, old_version)

    # when
    with closing(db.connect(path)) as conn:
        version = db.get_meta(conn, "schema_version")
        info = db.status(conn)
        stale = db.fts_search(conn, "lighthouse", 5)
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(notes)")}
        _add_note(conn, "new.md")
    with closing(db.connect(path)) as conn:
        kept = [r["path"] for r in conn.execute("SELECT path FROM notes")]

    # then
    counts = (version, info["notes"], info["chunks"], info["embedded_chunks"], stale)
    assert counts == (db.SCHEMA_VERSION, 0, 0, 0, [])
    assert "vault" in columns
    assert kept == ["new.md"]


def test_connect_keeps_current_schema(tmp_path: Path) -> None:
    # given
    path = tmp_path / "index.db"
    with closing(db.connect(path)) as conn:
        _add_note(conn, "kept.md")

    # when
    with closing(db.connect(path)) as conn:
        kept = [r["path"] for r in conn.execute("SELECT path FROM notes")]

    # then
    assert kept == ["kept.md"]


def test_connect_rebuild_clears_skipped_and_meta(tmp_path: Path) -> None:
    # given
    path = tmp_path / "index.db"
    skipped = SkippedFile("personal", "a.md", SkipReason.CONFLICTED, 1, 0.0)
    with closing(db.connect(path)) as conn:
        with conn:
            db.replace_skipped(conn, "personal", [skipped])
            db.set_meta(conn, "links:personal", "2")
            db.set_meta(conn, "warnings", "[]")
            db.set_meta(conn, "schema_version", "2")

    # when
    with closing(db.connect(path)) as conn:
        remaining = conn.execute("SELECT COUNT(*) FROM skipped").fetchone()[0]
        meta = (db.get_meta(conn, "links:personal"), db.get_meta(conn, "warnings"))

    # then
    assert (remaining, meta) == (0, (None, None))


def test_connect_refuses_rebuild_without_vec(monkeypatch: pytest.MonkeyPatch, tmp_path):
    # given
    path = tmp_path / "index.db"
    _make_old_index(path)

    def fail(conn):
        raise sqlite3.OperationalError("loading sqlite-vec: not available")

    monkeypatch.setattr(sqlite_vec, "load", fail)

    # when
    with pytest.raises(db.RebuildError, match="^rebuilding index: ") as caught:
        db.connect(path)

    # then
    assert "sqlite-vec" in str(caught.value)
    with closing(sqlite3.connect(path)) as old:
        assert old.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() == ("1",)
    path.unlink()


def _add_chunks(conn, vault: str, vectors: list[list[float]], tags: list[str] | None = None) -> None:
    with conn:
        note_id = db.upsert_note(
            conn,
            vault=vault,
            path=f"{vault}-{len(tags or [])}.md",
            title=vault,
            mtime=0.0,
            size=0,
            content_hash="z",
            tags=tags or [],
            aliases=[],
            indexed_at=0.0,
        )
        rows = [
            {
                "seq": i,
                "heading_path": "",
                "level": 0,
                "start_line": 1,
                "end_line": 1,
                "text": f"chunk {i}",
                "token_estimate": 2,
                "note_title": vault,
                "tags_text": "",
            }
            for i in range(len(vectors))
        ]
        db.insert_embeddings(conn, db.replace_chunks(conn, note_id, rows), vectors)


def _unit(*head: float) -> list[float]:
    vector = list(head) + [0.0] * (db.EMBEDDING_DIM - len(head))
    norm = sum(v * v for v in vector) ** 0.5
    return [v / norm for v in vector]


def test_vec_search_filters_before_limit(conn):
    # given
    _add_chunks(conn, "personal", [_unit(1.0, 0.01 * (i + 1)) for i in range(60)])
    _add_chunks(conn, "shared", [_unit(1.0, 1.0, 0.1 * j) for j in range(3)])

    # when
    rows = db.vec_search(conn, _unit(1.0), 3, vaults=["shared"])

    # then
    assert [r["vault"] for r in rows] == ["shared"] * 3


def test_vec_search_filters_tags_before_limit(conn):
    # given
    _add_chunks(conn, "personal", [_unit(1.0, 0.01 * (i + 1)) for i in range(60)])
    _add_chunks(conn, "personal", [_unit(1.0, 1.0)], tags=["garden"])

    # when
    rows = db.vec_search(conn, _unit(1.0), 3, tags=["garden"])

    # then
    assert [json.loads(r["tags"]) for r in rows] == [["garden"]]


def test_fts_search_filters_tags_before_limit(conn):
    # given
    _add_chunks(conn, "personal", [_unit(1.0)] * 60)
    _add_chunks(conn, "personal", [_unit(1.0)], tags=["garden"])

    # when
    rows = db.fts_search(conn, "chunk", 3, tags=["garden"])

    # then
    assert [json.loads(r["tags"]) for r in rows] == [["garden"]]


NOTES = [
    ("personal", "ideas.md"),
    ("personal", "projects/ideas.md"),
    ("shared", "ideas.md"),
    ("shared", "old/ideas.md"),
    ("shared", "a/plans.md"),
    ("personal", "b/plans.md"),
    ("personal", "x/my_notes.md"),
    ("personal", "x/myAnotes.md"),
]


@pytest.mark.parametrize(
    "path, vault, want",
    [
        pytest.param("ideas.md", None, [("personal", "ideas.md"), ("shared", "ideas.md")], id="exact-first"),
        pytest.param("ideas.md", "shared", [("shared", "ideas.md")], id="exact-in-vault"),
        pytest.param("old/ideas.md", None, [("shared", "old/ideas.md")], id="exact-folder"),
        pytest.param("plans.md", None, [("personal", "b/plans.md"), ("shared", "a/plans.md")], id="suffix-ordered"),
        pytest.param("plans.md", "shared", [("shared", "a/plans.md")], id="suffix-in-vault"),
        pytest.param("plans.md", "work", [], id="unknown-vault"),
        pytest.param("deas.md", None, [], id="no-partial-name"),
        pytest.param("%", None, [], id="percent-literal"),
        pytest.param("my_notes.md", None, [("personal", "x/my_notes.md")], id="underscore-literal"),
    ],
)
def test_find_notes(conn, path: str, vault: str | None, want: list[tuple[str, str]]) -> None:
    # given
    for note_vault, note_path in NOTES:
        _add_note(conn, note_path, note_vault)

    # when
    rows = db.find_notes(conn, path, vault)

    # then
    assert [(r["vault"], r["path"]) for r in rows] == want


def test_connect_waits_for_first_writer(tmp_path):
    # given
    path = tmp_path / "index.db"
    writer = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("CREATE TABLE first_write(x)")
    finish = threading.Timer(0.3, writer.execute, ["COMMIT"])
    finish.start()

    # when
    try:
        conn = db.connect(path)
    finally:
        finish.join()
        writer.close()

    # then
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn.close()


def _chunk(seq: int, heading: str, text: str) -> dict:
    return {
        "seq": seq,
        "heading_path": heading,
        "level": 1,
        "start_line": seq,
        "end_line": seq,
        "text": text,
        "token_estimate": 2,
        "note_title": "Garden",
        "tags_text": "",
    }


@pytest.mark.parametrize(
    "path, heading, want",
    [
        pytest.param("garden.md", "Garden > Herbs", ("first part", ["plants"]), id="found"),
        pytest.param("garden.md", "Herbs", None, id="missing-heading"),
        pytest.param("lake.md", "Garden > Herbs", None, id="missing-note"),
    ],
)
def test_find_section(conn, path: str, heading: str, want: tuple[str, list[str]] | None) -> None:
    # given
    with conn:
        note_id = db.upsert_note(
            conn,
            vault="personal",
            path="garden.md",
            title="Garden",
            mtime=0.0,
            size=0,
            content_hash="g",
            tags=["plants"],
            aliases=[],
            indexed_at=0.0,
        )
        db.replace_chunks(
            conn,
            note_id,
            [
                _chunk(2, "Garden > Herbs", "second part"),
                _chunk(1, "Garden > Herbs", "first part"),
                _chunk(0, "Garden", "top"),
            ],
        )

    # when
    row = db.find_section(conn, "personal", path, heading)

    # then
    if want is None:
        assert row is None
        return
    assert (row["text"], json.loads(row["tags"])) == want
    assert (row["vault"], row["path"], row["heading_path"]) == ("personal", "garden.md", "Garden > Herbs")
