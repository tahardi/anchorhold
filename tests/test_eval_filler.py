from __future__ import annotations

from pathlib import Path

from anchorhold import db as db_mod
from anchorhold import indexer
from anchorhold.config import Config
from anchorhold.eval_filler import write_filler
from anchorhold.vault_config import VaultConfig

RECALL_VAULT = Path(__file__).parent / "recall_vault"


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*.md"))}


def test_write_filler(tmp_path: Path, embedder):
    # given
    first, second = tmp_path / "first", tmp_path / "second"
    config = Config(vaults=[VaultConfig("filler", first)], db=tmp_path / "index.db")

    # when
    write_filler(first, 25, RECALL_VAULT, seed=0)
    write_filler(second, 25, RECALL_VAULT, seed=0)
    conn = db_mod.connect(config.db)
    indexer.run(conn, config, embedder=embedder)
    chunks = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    conn.close()

    # then
    assert chunks == 25
    assert _files(first) == _files(second)
