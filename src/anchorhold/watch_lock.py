from __future__ import annotations

from pathlib import Path

from filelock import FileLock, Timeout


def lock_path(db_path: Path) -> Path:
    return db_path.parent / "watching.lock"


def is_watching(db_path: Path) -> bool:
    path = lock_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(path, timeout=0)
    try:
        lock.acquire()
    except Timeout:
        return True
    lock.release()
    return False
