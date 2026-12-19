from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from anchorhold.index_lock import IndexBusyError, index_lock

HOLDER = """
import sys, time
from pathlib import Path
from anchorhold.index_lock import index_lock
with index_lock(Path(sys.argv[1])):
    print("held", flush=True)
    time.sleep(60)
"""


def test_index_lock(tmp_path: Path) -> None:
    # given
    db = tmp_path / "state" / "index.db"
    child = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(db)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "held"

        # when
        with pytest.raises(IndexBusyError) as busy:
            with index_lock(db, timeout=0.1):
                pass
    finally:
        child.kill()
        child.wait()

    # then
    assert "indexing.lock" in str(busy.value)
    assert (db.parent / "indexing.lock").exists()
    with index_lock(db, timeout=1):
        pass
