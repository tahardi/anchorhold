from __future__ import annotations

import dataclasses
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from anchorhold import db, eval_data
from anchorhold.config import Config
from anchorhold.eval_data import EvalError
from anchorhold.eval_freeze import freeze


def test_freeze(tmp_path: Path, shared_config: Config, embedder, monkeypatch: pytest.MonkeyPatch):
    # given
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    personal = shared_config.vault("personal").path
    (personal / ".obsidian").mkdir()
    (personal / ".obsidian" / "app.json").write_text("{}", encoding="utf-8", newline="")
    (personal / "projects" / "archive").mkdir(parents=True)
    (personal / "projects" / "archive" / "old.md").write_text("# Old\n\nold plans\n", encoding="utf-8", newline="")
    shared_config.exclude = [".obsidian", "archive"]
    shared_config.min_similarity = 0.6
    shared_config.vaults[1] = dataclasses.replace(shared_config.vaults[1], recall=False)
    folder = tmp_path / "eval"

    # when
    stats = freeze(folder, shared_config, embedder)

    # then
    copies = folder / "vaults"
    assert sorted(p.name for p in copies.iterdir()) == ["personal", "shared"]
    assert (copies / "personal" / "ideas.md").is_file()
    assert (copies / "shared" / "plans.md").is_file()
    assert not (copies / "personal" / ".obsidian").exists()
    assert (copies / "personal" / "projects").is_dir()
    assert not (copies / "personal" / "projects" / "archive").exists()
    frozen = eval_data.frozen_config(folder)
    assert [(v.name, v.path, v.shared, v.recall) for v in frozen.vaults] == [
        ("personal", copies / "personal", False, True),
        ("shared", copies / "shared", True, False),
    ]
    assert frozen.min_similarity == 0.6
    assert frozen.db == folder / "index.db"
    assert stats.added == 3
    with closing(db.connect(folder / "index.db")) as conn:
        assert db.status(conn)["notes"] == 3


@pytest.mark.parametrize(
    "case, error",
    [
        pytest.param(
            "existing-copy",
            "freezing vaults: {folder} already holds a frozen copy; delete it or pass another --folder",
            id="existing-copy",
        ),
        pytest.param("missing-vault", "freezing vaults: vault 'shared' not found: {path}", id="missing-vault"),
    ],
)
def test_freeze_refuses(tmp_path: Path, shared_config: Config, embedder, case: str, error: str):
    # given
    folder = tmp_path / "eval"
    shared = shared_config.vault("shared").path
    if case == "existing-copy":
        (folder / "vaults").mkdir(parents=True)
    else:
        shutil.rmtree(shared)

    # when
    with pytest.raises(EvalError) as raised:
        freeze(folder, shared_config, embedder)

    # then
    assert str(raised.value) == error.format(folder=folder, path=shared)
    assert not (folder / "config.yaml").exists()
