from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout


class IndexBusyError(Exception):
    pass


@contextmanager
def index_lock(db: Path, timeout: float = -1) -> Iterator[None]:
    path = db.parent / "indexing.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(path, timeout=timeout)
    try:
        lock.acquire()
    except Timeout as e:
        raise IndexBusyError(f"indexing: another index run holds {path}") from e
    try:
        yield
    finally:
        lock.release()
