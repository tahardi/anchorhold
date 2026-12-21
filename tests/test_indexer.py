import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from anchorhold import db as db_mod
from anchorhold import indexer
from anchorhold import search as search_mod
from anchorhold import vault as vault_mod
from anchorhold.config import Config
from anchorhold.index_lock import IndexBusyError, index_lock
from anchorhold.vault_config import VaultConfig


def test_initial_index(conn, config, embedder):
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.added == 7
    assert stats.deleted == 0
    info = db_mod.status(conn)
    assert info["notes"] == 7
    assert info["chunks"] > 10
    paths = {r["path"] for r in conn.execute("SELECT path FROM notes")}
    assert "projects/docker-setup.md" in paths
    assert not any(".obsidian" in p or ".trash" in p for p in paths)


def test_reindex_noop(conn, config, embedder):
    indexer.run(conn, config, embedder=embedder)
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.added == 0 and stats.updated == 0 and stats.deleted == 0
    assert stats.unchanged == 7
    assert not stats.changed


def test_modify_note(conn, config, embedder, vault):
    indexer.run(conn, config, embedder=embedder)
    note = vault / "recipes.md"
    note.write_text(note.read_text() + "\n## Tea\n\nSteep 3 minutes.\n")
    os.utime(note, (time.time() + 1, time.time() + 1))
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.updated == 1 and stats.added == 0
    rows = conn.execute("SELECT c.* FROM chunks c JOIN notes n ON n.id=c.note_id WHERE n.path='recipes.md'").fetchall()
    assert any("Tea" in r["heading_path"] for r in rows)


def test_touch_without_content_change(conn, config, embedder, vault):
    indexer.run(conn, config, embedder=embedder)
    note = vault / "recipes.md"
    os.utime(note, (time.time() + 5, time.time() + 5))
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.updated == 0 and stats.unchanged == 7


def test_delete_note_prunes(conn, config, embedder, vault):
    indexer.run(conn, config, embedder=embedder)
    (vault / "recipes.md").unlink()
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.deleted == 1
    assert conn.execute("SELECT COUNT(*) c FROM notes WHERE path='recipes.md'").fetchone()["c"] == 0
    orphans = conn.execute("SELECT COUNT(*) c FROM chunks WHERE note_id NOT IN (SELECT id FROM notes)").fetchone()["c"]
    assert orphans == 0
    if db_mod.has_vec(conn):
        vec_orphans = conn.execute(
            "SELECT COUNT(*) c FROM chunks_vec WHERE rowid NOT IN (SELECT id FROM chunks)"
        ).fetchone()["c"]
        assert vec_orphans == 0


def test_rename_note(conn, config, embedder, vault):
    indexer.run(conn, config, embedder=embedder)
    (vault / "recipes.md").rename(vault / "cooking.md")
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.added == 1 and stats.deleted == 1
    paths = {r["path"] for r in conn.execute("SELECT path FROM notes")}
    assert "cooking.md" in paths and "recipes.md" not in paths


def test_missing_vault_noop(conn, config, embedder, vault):
    config.vaults = [VaultConfig("personal", vault / "does-not-exist")]
    stats = indexer.run(conn, config, embedder=embedder)
    assert not stats.changed
    assert any("vault not found" in w for w in stats.warnings)


def test_tags_and_title_extracted(conn, config, embedder):
    indexer.run(conn, config, embedder=embedder)
    row = conn.execute("SELECT * FROM notes WHERE path='projects/docker-setup.md'").fetchone()
    assert row["title"] == "Docker Setup Guide"
    assert "docker" in row["tags"] and "infra" in row["tags"]
    assert "container-setup" in row["aliases"]


def test_embeddings_written(conn, config, embedder):
    if not db_mod.has_vec(conn):
        return
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.embedded > 0
    assert db_mod.unembedded_chunks(conn) == []


def test_run_without_vaults(conn, config, embedder):
    # given
    indexer.run(conn, config, embedder=embedder)
    config.vaults = []

    # when
    stats = indexer.run(conn, config, embedder=embedder)

    # then
    assert not stats.changed
    assert stats.warnings == ["indexing: no vaults configured; nothing to index"]
    assert db_mod.status(conn)["warnings"] == stats.warnings
    assert db_mod.status(conn)["notes"] == 7


def _notes(conn) -> list[tuple[str, str]]:
    return sorted((r["vault"], r["path"]) for r in conn.execute("SELECT vault, path FROM notes"))


def test_run_indexes_every_vault(conn, shared_config, embedder):
    # when
    first = indexer.run(conn, shared_config, embedder=embedder)
    second = indexer.run(conn, shared_config, embedder=embedder)

    # then
    assert (first.added, first.embedded) == (3, 3)
    assert (second.added, second.updated, second.unchanged) == (0, 0, 3)
    rows = conn.execute(
        "SELECT n.vault, c.text FROM chunks c JOIN notes n ON n.id = c.note_id WHERE n.path = 'ideas.md'"
    ).fetchall()
    texts = {r["vault"]: r["text"] for r in rows}
    assert "herb garden" in texts["personal"] and "fence blue" in texts["shared"]


def _delete_folder(folder):
    shutil.rmtree(folder)


def _empty_folder(folder):
    for note in folder.iterdir():
        note.unlink()


@pytest.mark.parametrize(
    "make_unavailable",
    [
        pytest.param(_delete_folder, id="deleted-folder"),
        pytest.param(_empty_folder, id="emptied-folder"),
    ],
)
def test_run_keeps_unavailable_vault(conn, shared_config, embedder, make_unavailable):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    make_unavailable(shared_config.vault("shared").path)

    # when
    stats = indexer.run(conn, shared_config, embedder=embedder)

    # then
    assert _notes(conn) == [("personal", "ideas.md"), ("shared", "ideas.md"), ("shared", "plans.md")]
    assert stats.deleted == 0
    assert [w for w in stats.warnings if w.startswith("indexing shared:")]


def test_run_removes_unconfigured_vault(conn, shared_config, embedder):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    shared_config.vaults = [shared_config.vault("personal")]

    # when
    stats = indexer.run(conn, shared_config, embedder=embedder)

    # then
    assert _notes(conn) == [("personal", "ideas.md")]
    assert stats.deleted == 2
    assert (
        conn.execute("SELECT COUNT(*) c FROM chunks WHERE note_id NOT IN (SELECT id FROM notes)").fetchone()["c"] == 0
    )


def test_run_full_warns_about_missing_vault(conn, shared_config, embedder):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    shutil.rmtree(shared_config.vault("shared").path)

    # when
    stats = indexer.run(conn, shared_config, full=True, embedder=embedder)

    # then
    assert _notes(conn) == [("personal", "ideas.md")]
    warnings = [w for w in stats.warnings if w.startswith("indexing shared:")]
    assert warnings and "return when the folder does" in warnings[0]


@pytest.mark.parametrize(
    "deleted, remaining",
    [
        pytest.param("plans.md", [("personal", "ideas.md"), ("shared", "ideas.md")], id="unique-name"),
        pytest.param("ideas.md", [("personal", "ideas.md"), ("shared", "plans.md")], id="name-in-both-vaults"),
    ],
)
def test_run_reports_deleted_files(conn, shared_config, embedder, deleted, remaining):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    (shared_config.vault("shared").path / deleted).unlink()

    # when
    stats = indexer.run(conn, shared_config, embedder=embedder)

    # then
    assert _notes(conn) == remaining
    assert stats.deleted == 1


class _RaisingEmbedder:
    model_name = "fake-embedder-for-tests"

    def __init__(self, error: BaseException) -> None:
        self.error = error

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise self.error


class _CountingEmbedder:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.model_name = inner.model_name
        self.calls = 0
        self.texts: list[str] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.texts.extend(texts)
        return self.inner.embed(texts)


@pytest.mark.parametrize("error", [RuntimeError("model download failed"), KeyboardInterrupt()])
def test_run_repairs_missing_embeddings(conn, config, embedder, error):
    # given
    try:
        indexer.run(conn, config, embedder=_RaisingEmbedder(error))
    except KeyboardInterrupt:
        pass
    assert db_mod.unembedded_chunks(conn) != []

    # when
    stats = indexer.run(conn, config, embedder=embedder)

    # then
    assert stats.unchanged == 7
    assert stats.embedded > 0
    assert db_mod.unembedded_chunks(conn) == []


def test_run_skips_embedder_when_nothing_missing(conn, config, embedder, vault):
    # given
    (vault / "empty.md").write_text("")
    indexer.run(conn, config, embedder=embedder)
    counting = _CountingEmbedder(embedder)

    # when
    stats = indexer.run(conn, config, embedder=counting)

    # then
    assert counting.calls == 0
    assert stats.embedded == 0


def test_run_embeds_title_heading_and_text(conn, config, embedder, vault):
    # given
    shutil.rmtree(vault)
    vault.mkdir()
    (vault / "garden.md").write_text("Intro about soil.\n\n## Tomatoes\n\nPrune the suckers.\n")
    counting = _CountingEmbedder(embedder)

    # when
    indexer.run(conn, config, embedder=counting)

    # then
    assert sorted(counting.texts) == ["garden\nIntro about soil.", "garden > Tomatoes\nPrune the suckers."]


@pytest.fixture
def online_only(monkeypatch):
    mtimes: set[float] = set()
    monkeypatch.setattr(vault_mod, "is_online_only", lambda st: st.st_mtime in mtimes)

    def mark(path, mtime: float) -> None:
        os.utime(path, (mtime, mtime))
        mtimes.add(mtime)

    return mark


def _skipped(conn) -> list[tuple[str, str]]:
    return [(r["path"], r["reason"]) for r in db_mod.list_skipped(conn)]


def test_run_online_only(conn, config, embedder, vault, online_only, monkeypatch):
    # given
    indexer.run(conn, config, embedder=embedder)
    (vault / "offline.md").write_text("# Offline\n\nwater the ferns\n", encoding="utf-8", newline="")
    online_only(vault / "offline.md", 2_000_000_000.0)
    online_only(vault / "recipes.md", 2_000_000_001.0)

    def refuse(path):
        raise AssertionError(f"opened {path}")

    monkeypatch.setattr(Path, "read_bytes", refuse)

    # when
    stats = indexer.run(conn, config, embedder=embedder)

    # then
    assert (stats.added, stats.updated, stats.deleted) == (0, 0, 0)
    assert _skipped(conn) == [("offline.md", "online-only"), ("recipes.md", "online-only")]
    assert [r.path for r in search_mod.search(conn, "autolyse", mode="keyword")] == ["recipes.md"]


def test_run_incomplete_scan_deletes_nothing(conn, config, embedder, vault, monkeypatch):
    # given
    (vault / "projects" / "plan (conflicted copy 2026-12-01).md").write_text("# Plan\n", encoding="utf-8", newline="")
    (vault / "plan (conflicted copy 2026-12-02).md").write_text("# Plan\n", encoding="utf-8", newline="")
    indexer.run(conn, config, embedder=embedder)
    (vault / "plan (conflicted copy 2026-12-02).md").unlink()
    scan = vault_mod.scan

    def partial(vault_config, exclude):
        result = scan(vault_config, exclude)
        result.notes = [n for n in result.notes if not n.path.startswith("projects/")]
        result.skipped = [s for s in result.skipped if not s.path.startswith("projects/")]
        result.links = 0
        result.unreadable = ["projects"]
        return result

    monkeypatch.setattr(vault_mod, "scan", partial)

    # when
    stats = indexer.run(conn, config, embedder=embedder)

    # then
    assert stats.deleted == 0
    assert db_mod.status(conn)["notes"] == 7
    assert _skipped(conn) == [("projects/plan (conflicted copy 2026-12-01).md", "conflicted copy")]
    assert [w for w in stats.warnings if "could not read" in w] == [
        "indexing personal: could not read projects; no notes were removed this run"
    ]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot make a folder unreadable with chmod")
def test_run_unreadable_vault(conn, config, embedder, vault):
    # given
    indexer.run(conn, config, embedder=embedder)
    vault.chmod(0)

    # when
    try:
        stats = indexer.run(conn, config, embedder=embedder)
    finally:
        vault.chmod(0o755)

    # then
    assert stats.deleted == 0
    assert db_mod.status(conn)["notes"] == 7
    assert [w for w in stats.warnings if w.startswith("indexing personal:")] == [
        f"indexing personal: could not read {vault}; no notes were removed this run"
    ]


def test_run_saves_warnings(conn, config, embedder):
    # given
    indexer.run(conn, config, embedder=embedder)
    renamed = type(embedder)()
    renamed.model_name = "another-model"

    # when
    indexer.run(conn, config, embedder=renamed)
    changed = db_mod.status(conn)["warnings"]
    indexer.run(conn, config, embedder=embedder)
    clean = db_mod.status(conn)["warnings"]

    # then
    assert [w for w in changed if "embedding model changed" in w]
    assert not [w for w in clean if "embedding model changed" in w]


def _download(path) -> None:
    os.utime(path, (2_100_000_000.0, 2_100_000_000.0))


def _delete(path) -> None:
    path.unlink()


@pytest.mark.parametrize(
    "name, change, indexed",
    [
        pytest.param("garden.md", _download, ["garden.md"], id="becomes-usable"),
        pytest.param("garden.md", _delete, [], id="online-only-deleted"),
        pytest.param("garden (conflicted copy 2026-12-01).md", _delete, [], id="conflicted-deleted"),
    ],
)
def test_run_clears_skip_record(conn, config, embedder, vault, online_only, name, change, indexed):
    # given
    path = vault / name
    path.write_text("# Garden\n\nplant tomatoes\n", encoding="utf-8", newline="")
    if "conflicted" not in name:
        online_only(path, 2_000_000_000.0)
    indexer.run(conn, config, embedder=embedder)
    assert len(_skipped(conn)) == 1
    assert not search_mod.search(conn, "tomatoes", mode="keyword")

    # when
    change(path)
    indexer.run(conn, config, embedder=embedder)

    # then
    assert _skipped(conn) == []
    assert [r.path for r in search_mod.search(conn, "tomatoes", mode="keyword")] == indexed


def test_run_busy(conn, config, embedder):
    # given
    held = index_lock(config.db)

    # when
    with held, pytest.raises(IndexBusyError):
        indexer.run(conn, config, embedder=embedder, lock_timeout=0.1)

    # then
    assert db_mod.status(conn)["notes"] == 0
    assert indexer.run(conn, config, embedder=embedder, lock_timeout=0.1).added == 7


def test_run_releases_lock_after_failure(conn, config, embedder, monkeypatch):
    # given
    def fail(*args) -> None:
        raise RuntimeError("scan failed")

    monkeypatch.setattr(indexer, "_remove_unconfigured", fail)

    # when
    with pytest.raises(RuntimeError, match="scan failed"):
        indexer.run(conn, config, embedder=embedder)

    # then
    monkeypatch.undo()
    assert indexer.run(conn, config, embedder=embedder, lock_timeout=0.1).added == 7


def test_run_together(config, embedder):
    # given
    def index() -> indexer.IndexStats:
        c = db_mod.connect(config.db)
        try:
            return indexer.run(c, config, embedder=embedder)
        finally:
            c.close()

    # when
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = [pool.submit(index) for _ in range(2)]
        stats = [r.result(timeout=60) for r in runs]

    # then
    assert sorted(s.added for s in stats) == [0, 7]


def test_run_indexes_quarto_and_rmarkdown(conn, config, embedder, vault) -> None:
    # given
    shutil.rmtree(vault)
    vault.mkdir()
    (vault / "report.qmd").write_text("# Report\n\nThe heron nests here.\n")
    (vault / "model.Rmd").write_text("# Model\n\nThe plover feeds here.\n")
    (vault / "code.Rmd").write_text("```{r}\nbootstrap(ages)\n```\n")

    # when
    indexer.run(conn, config, embedder=embedder)

    # then
    assert [r.path for r in search_mod.search(conn, "heron", mode="keyword")] == ["report.qmd"]
    assert [r.path for r in search_mod.search(conn, "plover", mode="keyword")] == ["model.Rmd"]
    assert [r.path for r in search_mod.search(conn, "bootstrap", mode="keyword")] == ["code.Rmd"]


def test_run_reparses_after_schema_bump(tmp_path: Path, embedder) -> None:
    # given
    root = tmp_path / "vault"
    root.mkdir()
    (root / "plan.md").write_text("```\n# Code Title\n#fake\n```\n\n# Real Title\n\n#real\n")
    config = Config(vaults=[VaultConfig("personal", root)], db=tmp_path / "index.db")
    with closing(db_mod.connect(config.db)) as conn:
        indexer.run(conn, config, embedder=embedder)
        with conn:
            conn.execute("UPDATE notes SET title='Code Title', tags='[\"fake\"]'")
            db_mod.set_meta(conn, "schema_version", "2")

    # when
    with closing(db_mod.connect(config.db)) as conn:
        stats = indexer.run(conn, config, embedder=embedder)
        rows = [(r["title"], r["tags"]) for r in conn.execute("SELECT title, tags FROM notes")]

    # then
    assert (rows, stats.added) == ([("Real Title", '["real"]')], 1)
