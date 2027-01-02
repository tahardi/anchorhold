from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

import yaml

from . import config_file, db, indexer
from .config import Config
from .embedder import Embedder
from .eval_data import EvalError
from .indexer import IndexStats


def freeze(folder: Path, config: Config, embedder: Embedder | None = None) -> IndexStats:
    copies = folder / "vaults"
    if copies.exists() or (folder / "config.yaml").exists():
        raise EvalError(f"freezing vaults: {folder} already holds a frozen copy; delete it or pass another --folder")
    for v in config.vaults:
        if not v.path.is_dir():
            raise EvalError(f"freezing vaults: vault {v.name!r} not found: {v.path}")
    vaults = []
    for v in config.vaults:
        shutil.copytree(v.path, copies / v.name, ignore=shutil.ignore_patterns(*config.exclude))
        vaults.append(dataclasses.replace(v, path=copies / v.name))
    frozen = dataclasses.replace(config, vaults=vaults, db=folder / "index.db")
    with (folder / "config.yaml").open("w", encoding="utf-8", newline="") as f:
        yaml.safe_dump(config_file.to_data(frozen), f, sort_keys=False, allow_unicode=True)
    conn = db.connect(frozen.db)
    try:
        return indexer.run(conn, frozen, full=True, embedder=embedder)
    finally:
        conn.close()
