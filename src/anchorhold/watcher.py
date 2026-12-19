from __future__ import annotations

import sqlite3
import sys
import threading
import time
from pathlib import Path

from filelock import FileLock, Timeout
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.api import ObservedWatch

from . import db, indexer
from .config import Config
from .debounce import Debounce
from .embedder import Embedder
from .index_lock import IndexBusyError
from .vault_config import VaultConfig

CHANGES = {"created", "modified", "deleted", "moved"}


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


class Watcher:
    def __init__(
        self,
        config: Config,
        embedder: Embedder,
        *,
        quiet: float = 2,
        longest: float = 30,
        retry: float = 30,
        rescan: float = 900,
    ) -> None:
        self.config = config
        self.embedder = embedder
        self.retry = retry
        self.rescan = rescan
        self.runs = 0
        self.watching = False
        self._tick = quiet / 4
        self._debounce = Debounce(quiet, longest)
        self._changes = threading.Lock()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._observer = None
        self._watches: dict[str, ObservedWatch] = {}
        self._gone: set[str] = set()
        self._last = 0.0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="anchorhold-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._thread is not None:
            self._thread.join()

    def changed(self, vault: VaultConfig, event: FileSystemEvent) -> None:
        if event.event_type not in CHANGES or (event.is_directory and event.event_type == "modified"):
            return
        paths = [event.src_path, getattr(event, "dest_path", "")]
        if not any(self._counts(vault, str(p)) for p in paths if p):
            return
        if event.event_type == "deleted" and Path(str(event.src_path)) == vault.path:
            self._gone.add(vault.name)
        with self._changes:
            self._debounce.touch(time.monotonic())

    def _counts(self, vault: VaultConfig, path: str) -> bool:
        try:
            parts = Path(path).relative_to(vault.path).parts
        except ValueError:
            return False
        return not any(p in self.config.exclude or p.startswith((".", "~$")) for p in parts)

    def _run(self) -> None:
        lock = FileLock(lock_path(self.config.db), timeout=0)
        lock_path(self.config.db).parent.mkdir(parents=True, exist_ok=True)
        while not self._take(lock):
            if self._stopping.wait(self.retry):
                return
        self.watching = True
        conn = None
        try:
            conn = db.connect(self.config.db)
            self._watch(conn)
            self._index(conn)
            while not self._stopping.wait(self._tick):
                now = time.monotonic()
                if now - self._last >= self.rescan:
                    self._watch(conn)
                    self._index(conn)
                elif self._due(now):
                    self._index(conn)
        except Exception as e:
            print(f"watching: {type(e).__name__}: {e}", file=sys.stderr)
        finally:
            self._unwatch(conn)
            self.watching = False
            lock.release()

    @staticmethod
    def _take(lock: FileLock) -> bool:
        try:
            lock.acquire()
        except Timeout:
            return False
        return True

    def _due(self, now: float) -> bool:
        with self._changes:
            return self._debounce.due(now)

    def _index(self, conn: db.Connection) -> None:
        with self._changes:
            self._debounce.clear()
        self._last = time.monotonic()
        try:
            indexer.run(conn, self.config, embedder=self.embedder, lock_timeout=self.retry)
        except IndexBusyError:
            with self._changes:
                self._debounce.touch(time.monotonic())
        except Exception as e:
            print(f"indexing: {type(e).__name__}: {e}", file=sys.stderr)
        self.runs += 1

    def _watch(self, conn: db.Connection) -> None:
        problems: list[str] = []
        if self._observer is None:
            observer = Observer()
            try:
                observer.start()
                self._observer = observer
            except Exception as e:
                problems.append(f"watching: {e}; changes are found by the regular rescan instead")
        if self._observer is not None:
            for vault in self.config.vaults:
                problem = self._rewatch(vault)
                if problem:
                    problems.append(problem)
        self._warn(conn, "; ".join(problems))

    @staticmethod
    def _warn(conn: db.Connection, warning: str) -> None:
        try:
            db.set_meta(conn, db.WATCH_WARNING, warning)
            conn.commit()
        except sqlite3.Error as e:
            print(f"saving watch warning: {e}", file=sys.stderr)

    def _rewatch(self, vault: VaultConfig) -> str | None:
        watch = self._watches.get(vault.name)
        if watch is not None and (vault.name in self._gone or not vault.path.is_dir()):
            self._unschedule(watch)
            del self._watches[vault.name]
        self._gone.discard(vault.name)
        if vault.name in self._watches or not vault.path.is_dir():
            return None
        handler = _Handler(self, vault)
        try:
            self._watches[vault.name] = self._observer.schedule(handler, str(vault.path), recursive=True)
        except Exception as e:
            return f"watching {vault.name}: {e}; changes are found by the regular rescan instead"
        return None

    def _unschedule(self, watch: ObservedWatch) -> None:
        try:
            self._observer.unschedule(watch)
        except Exception:
            pass

    def _unwatch(self, conn: db.Connection | None) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join()
            self._observer = None
        self._watches.clear()
        if conn is not None:
            self._warn(conn, "")
            conn.close()


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher: Watcher, vault: VaultConfig) -> None:
        self.watcher = watcher
        self.vault = vault

    def on_any_event(self, event: FileSystemEvent) -> None:
        self.watcher.changed(self.vault, event)
