from anchorhold import db


def test_connect_loads_sqlite_vec(tmp_path):
    conn = db.connect(tmp_path / "index.db")
    assert db.has_vec(conn)
