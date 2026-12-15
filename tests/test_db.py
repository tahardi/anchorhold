from contextlib import closing

import pytest

from anchorhold import db, indexer


def test_connect_loads_sqlite_vec(tmp_path):
    with closing(db.connect(tmp_path / "index.db")) as conn:
        assert db.has_vec(conn)


@pytest.mark.parametrize(
    "separator, query, expected_path",
    [
        pytest.param(
            "\\", "projects\\docker-setup.md", "projects/docker-setup.md", id="windows-backslash"
        ),
        pytest.param(
            "\\", "projects/docker-setup.md", "projects/docker-setup.md", id="windows-slash"
        ),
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
