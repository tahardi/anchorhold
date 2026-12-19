import sqlite3
from contextlib import closing

import pytest

from anchorhold import db, indexer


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
def test_get_note_by_path_backslash(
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
    row = db.get_note_by_path(conn, query)

    # then
    assert (row["path"] if row else None) == expected_path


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
INSERT INTO meta(key, value) VALUES('schema_version', '1');
INSERT INTO notes(path, title, mtime, size, content_hash, indexed_at) VALUES('old.md', 'Old', 0, 0, 'x', 0);
"""


def _add_note(conn, path: str) -> None:
    with conn:
        db.upsert_note(
            conn,
            vault="personal",
            path=path,
            title="New",
            mtime=0.0,
            size=0,
            content_hash="y",
            tags=[],
            aliases=[],
            indexed_at=0.0,
        )


def test_connect_rebuilds_old_schema(tmp_path):
    # given
    path = tmp_path / "index.db"
    with closing(sqlite3.connect(path)) as old:
        old.executescript(V1_DDL)

    # when
    with closing(db.connect(path)) as conn:
        version = db.get_meta(conn, "schema_version")
        notes = conn.execute("SELECT COUNT(*) c FROM notes").fetchone()["c"]
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(notes)")}
        _add_note(conn, "new.md")
    with closing(db.connect(path)) as conn:
        kept = [r["path"] for r in conn.execute("SELECT path FROM notes")]

    # then
    assert (version, notes, "vault" in columns, kept) == ("2", 0, True, ["new.md"])
