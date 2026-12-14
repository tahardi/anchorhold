from contextlib import closing

from anchorhold import db


def test_connect_loads_sqlite_vec(tmp_path):
    with closing(db.connect(tmp_path / "index.db")) as conn:
        assert db.has_vec(conn)
