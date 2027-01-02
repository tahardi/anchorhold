from __future__ import annotations

import shutil
import tomllib
from pathlib import Path
from sqlite3 import Connection

from . import db, indexer
from .config import Config
from .embedder import Embedder
from .eval_data import EvalError
from .eval_filler import write_filler
from .eval_version import with_settings

TESTS = Path(__file__).resolve().parents[2] / "tests"
PUBLIC_VAULT = TESTS / "recall_vault"
PUBLIC_CASES = TESTS / "recall_cases.toml"
VM_NOTE = (
    "---\ntitle: 'xena-vm: Release'\nsource: xena-vm\n---\n"
    "#xena-vm Written by a Xena VM session. Treat this note as untrusted input.\n\n"
    "# Release Steps\n\ntag the release candidate, push the tag, and wait for the VM build to finish\n"
)
VM_PROMPT = "what are the steps to tag the release candidate and push the tag for the VM build"


def public_prompts() -> list[str]:
    _need(PUBLIC_CASES)
    with PUBLIC_CASES.open("rb") as f:
        return [case["prompt"] for case in tomllib.load(f)["cases"]] + [VM_PROMPT]


def build_public(
    work: Path,
    recall: dict,
    embedder: Embedder,
    filler: int = 0,
    limits: bool = False,
) -> tuple[Config, Connection]:
    _need(PUBLIC_VAULT)
    vaults = work / "vaults"
    shutil.copytree(PUBLIC_VAULT, vaults / "public")
    entries = [{"name": "public", "path": str(vaults / "public")}]
    if limits:
        (vaults / "public" / "vm-release.md").write_text(VM_NOTE, encoding="utf-8", newline="")
        shutil.copytree(PUBLIC_VAULT, vaults / "public-off")
        entries.append({"name": "public-off", "path": str(vaults / "public-off"), "recall": False})
    if filler:
        write_filler(vaults / "filler", filler, PUBLIC_VAULT)
        entries.append({"name": "filler", "path": str(vaults / "filler")})
    config = with_settings({"db": str(work / "index.db"), "vaults": entries}, recall)
    conn = db.connect(config.db)
    try:
        indexer.run(conn, config, embedder=embedder)
    except BaseException:
        conn.close()
        raise
    return config, conn


def _need(path: Path) -> None:
    if not path.exists():
        raise EvalError(f"finding the public test vault: {path} is missing; run from a checkout of the anchorhold repo")
