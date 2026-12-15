from contextlib import closing

import pytest

from anchorhold import db, indexer


def test_connect_loads_sqlite_vec(tmp_path):
    with closing(db.connect(tmp_path / "index.db")) as conn:
        assert db.has_vec(conn)


@pytest.mark.parametrize(
    "separator, expected_path",
    [
        pytest.param("\\", "projects/docker-setup.md", id="windows-separator-finds-note"),
        pytest.param("/", None, id="posix-separator-keeps-backslash"),
    ],
)
def test_get_note_by_path_backslash(monkeypatch, conn, config, embedder, separator, expected_path):
    # given
    monkeypatch.setattr(db, "PATH_SEPARATOR", separator)
    indexer.run(conn, config, embedder=embedder)

    # when
    row = db.get_note_by_path(conn, "projects\\docker-setup.md")

    # then
    assert (row["path"] if row else None) == expected_path
