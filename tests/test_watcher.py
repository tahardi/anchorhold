from __future__ import annotations

import shutil
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from anchorhold import db as db_mod
from anchorhold import indexer
from anchorhold import watcher as watcher_mod
from anchorhold.config import Config
from anchorhold.index_lock import index_lock
from anchorhold.watcher import Watcher

FAST = {"quiet": 0.1, "longest": 1.0, "retry": 0.1}
SETTLE_SECONDS = 15.0


def _wait(predicate: Callable[[], bool], seconds: float = SETTLE_SECONDS) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _paths(config: Config) -> set[str]:
    conn = db_mod.connect(config.db)
    try:
        return set(db_mod.existing_notes(conn, "personal"))
    finally:
        conn.close()


def _text(config: Config, path: str) -> str:
    conn = db_mod.connect(config.db)
    try:
        rows = conn.execute(
            "SELECT c.text FROM chunks c JOIN notes n ON n.id = c.note_id WHERE n.path = ?",
            (path,),
        ).fetchall()
        return "\n".join(r["text"] for r in rows)
    finally:
        conn.close()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


@pytest.fixture
def watchers(config: Config, embedder) -> Iterator[Callable[..., Watcher]]:
    started: list[Watcher] = []

    def start(**kwargs) -> Watcher:
        w = Watcher(config, embedder, **{**FAST, "rescan": 60.0, **kwargs})
        w.start()
        started.append(w)
        return w

    yield start
    for w in started:
        w.stop()


def test_Watcher_catches_up(config: Config, vault: Path, watchers):
    # given
    _write(vault / "before.md", "# Before\n\nwritten while no session was open\n")

    # when
    watchers()

    # then
    assert _wait(lambda: "before.md" in _paths(config))


def _create(vault: Path) -> tuple[str, str | None]:
    _write(vault / "heron.md", "# Heron\n\nnests by the pond\n")
    return "heron.md", "nests by the pond"


def _edit(vault: Path) -> tuple[str, str | None]:
    _write(vault / "recipes.md", "# Recipes\n\nthe kettle whistles at dawn\n")
    return "recipes.md", "kettle whistles at dawn"


def _rename(vault: Path) -> tuple[str, str | None]:
    (vault / "recipes.md").rename(vault / "renamed.md")
    return "renamed.md", None


def _move_into_place(vault: Path) -> tuple[str, str | None]:
    _write(vault / ".heron.md.tmp", "# Heron\n\nsaved under a temporary name\n")
    (vault / ".heron.md.tmp").rename(vault / "heron.md")
    return "heron.md", "saved under a temporary name"


def _delete(vault: Path) -> tuple[str, str | None]:
    (vault / "recipes.md").unlink()
    return "recipes.md", None


@pytest.mark.parametrize(
    "change, gone",
    [
        pytest.param(_create, None, id="create"),
        pytest.param(_edit, None, id="edit"),
        pytest.param(_rename, "recipes.md", id="rename"),
        pytest.param(_move_into_place, None, id="move-into-place"),
        pytest.param(_delete, "recipes.md", id="delete"),
    ],
)
def test_Watcher_indexes_changes(config: Config, vault: Path, watchers, change, gone: str | None):
    # given
    w = watchers()
    assert _wait(lambda: w.runs >= 1 and "recipes.md" in _paths(config))

    # when
    path, text = change(vault)

    # then
    if gone == path:
        assert _wait(lambda: path not in _paths(config))
    else:
        assert _wait(lambda: path in _paths(config) and (text is None or text in _text(config, path)))
        assert gone is None or gone not in _paths(config)


def test_Watcher_ignores_skipped_folders(config: Config, vault: Path, watchers):
    # given
    config.exclude.append("drafts")
    w = watchers()
    assert _wait(lambda: w.runs >= 1)
    runs = w.runs

    # when
    _write(vault / ".obsidian" / "workspace.json", "{}")
    _write(vault / ".sync" / "state.md", "# State\n")
    _write(vault / "drafts" / "idea.md", "# Idea\n")
    time.sleep(1.0)

    # then
    assert w.runs == runs


def test_Watcher_one_at_a_time(watchers):
    # given
    first = watchers()
    assert _wait(lambda: first.watching)
    second = watchers()
    time.sleep(0.5)
    assert not second.watching

    # when
    first.stop()

    # then
    assert _wait(lambda: second.watching)
    assert not first.watching


def test_Watcher_survives_missing_vault(config: Config, vault: Path, watchers):
    # given
    w = watchers(rescan=60.0)
    assert _wait(lambda: w.runs >= 1)
    shutil.rmtree(vault)
    time.sleep(1.0)
    _write(vault / "returned.md", "# Returned\n\nthe folder came back\n")
    assert _wait(lambda: "returned.md" in _paths(config))

    # when
    _write(vault / "after.md", "# After\n\nwritten once the folder is watched again\n")

    # then
    assert _wait(lambda: "after.md" in _paths(config), seconds=2.0)
    assert w.watching


def test_Watcher_waits_for_index_run(config: Config, vault: Path, watchers):
    # given
    w = watchers()
    assert _wait(lambda: w.runs >= 1)

    # when
    with index_lock(config.db):
        _write(vault / "queued.md", "# Queued\n\nwritten during another index run\n")
        time.sleep(1.0)
        during = _paths(config)

    # then
    assert "queued.md" not in during
    assert _wait(lambda: "queued.md" in _paths(config))


def test_Watcher_survives_start_error(
    config: Config,
    watchers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    # given
    connect = db_mod.connect
    failed: list[bool] = []

    def flaky(path):
        if threading.current_thread().name == "anchorhold-watcher" and not failed:
            failed.append(True)
            raise sqlite3.OperationalError("database is locked")
        return connect(path)

    monkeypatch.setattr(db_mod, "connect", flaky)

    # when
    w = watchers()

    # then
    assert _wait(lambda: "recipes.md" in _paths(config))
    assert w.watching
    assert "watching: OperationalError: database is locked" in capsys.readouterr().err


class _BrokenObserver:
    def start(self) -> None:
        raise OSError("inotify watch limit reached")


def test_Watcher_falls_back(config: Config, vault: Path, watchers, monkeypatch: pytest.MonkeyPatch):
    # given
    monkeypatch.setattr(watcher_mod, "Observer", _BrokenObserver)
    w = watchers(rescan=0.3)
    assert _wait(lambda: w.runs >= 1)

    # when
    _write(vault / "late.md", "# Late\n\nfound by the regular rescan\n")

    # then
    assert _wait(lambda: "late.md" in _paths(config))
    conn = db_mod.connect(config.db)
    warnings = db_mod.status(conn)["warnings"]
    conn.close()
    w.stop()
    conn = db_mod.connect(config.db)
    after = db_mod.status(conn)["warnings"]
    conn.close()
    assert "watching: inotify watch limit reached; changes are picked up every 0.005 minutes instead" in warnings
    assert not any(w.startswith("watching") for w in after), after


class _RefusingObserver(watcher_mod.Observer):
    def schedule(self, *args, **kwargs):
        raise OSError("too many folders to watch")


def test_Watcher_falls_back_per_vault(config: Config, watchers, monkeypatch: pytest.MonkeyPatch):
    # given
    monkeypatch.setattr(watcher_mod, "Observer", _RefusingObserver)

    # when
    w = watchers()
    assert _wait(lambda: w.runs >= 1)
    time.sleep(1.0)

    # then
    assert w.runs == 1
    conn = db_mod.connect(config.db)
    warnings = db_mod.status(conn)["warnings"]
    conn.close()
    assert "watching personal: too many folders to watch; changes are picked up every 1 minutes instead" in warnings


def test_Watcher_survives_index_error(
    config: Config,
    vault: Path,
    watchers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    # given
    real = indexer.run
    calls: list[int] = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("disk hiccup")
        return real(*args, **kwargs)

    monkeypatch.setattr(indexer, "run", flaky)

    # when
    watchers(rescan=0.3)

    # then
    assert _wait(lambda: "recipes.md" in _paths(config))
    assert "indexing: RuntimeError: disk hiccup" in capsys.readouterr().err
