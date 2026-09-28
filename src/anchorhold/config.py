"""Configuration: ~/.config/anchorhold/config.toml with env-var overrides."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_EXCLUDE = [".obsidian", ".trash", ".git", ".smart-env"]
CONFIG_PATH = Path("~/.config/anchorhold/config.toml").expanduser()
DEFAULT_DB = Path("~/.local/state/anchorhold/index.db").expanduser()


@dataclass
class Config:
    vault: Path | None
    db: Path
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    default_limit: int = 8


def load(config_path: Path | None = None) -> Config:
    path = config_path or CONFIG_PATH
    data: dict = {}
    if path.is_file():
        with open(path, "rb") as f:
            data = tomllib.load(f)

    vault_raw = os.environ.get("ANCHORHOLD_VAULT") or data.get("vault")
    db_raw = os.environ.get("ANCHORHOLD_DB") or data.get("db")

    vault = Path(vault_raw).expanduser() if vault_raw else None
    db = Path(db_raw).expanduser() if db_raw else DEFAULT_DB

    index = data.get("index", {})
    search = data.get("search", {})
    return Config(
        vault=vault,
        db=db,
        exclude=list(index.get("exclude", DEFAULT_EXCLUDE)),
        default_limit=int(search.get("default_limit", 8)),
    )
