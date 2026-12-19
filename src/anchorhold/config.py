from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .vault_config import VaultConfig

DEFAULT_EXCLUDE = [".obsidian", ".trash", ".git", ".smart-env"]
CONFIG_PATH = Path("~/.config/anchorhold/config.toml").expanduser()
DEFAULT_DB = Path("~/.local/state/anchorhold/index.db").expanduser()
ENV_DB = DEFAULT_DB.parent / "env-index.db"
DEFAULT_VAULT_NAME = "personal"
VAULT_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
TOML_LINE = re.compile(r"at line (\d+)")


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    vaults: list[VaultConfig]
    db: Path
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    default_limit: int = 8
    recall_enabled: bool = True
    min_similarity: float = 0.5

    def vault(self, name: str) -> VaultConfig | None:
        return next((v for v in self.vaults if v.name == name), None)

    def write_vault(self) -> VaultConfig | None:
        return next((v for v in self.vaults if not v.shared), None)


def load(config_path: Path | None = None) -> Config:
    path = config_path or CONFIG_PATH
    data: dict = {}
    if path.is_file():
        data = _parse(path)

    env_vault = os.environ.get("ANCHORHOLD_VAULT")
    env_db = os.environ.get("ANCHORHOLD_DB")
    if env_vault:
        vaults = [VaultConfig(DEFAULT_VAULT_NAME, _path(env_vault))]
        db = _path(env_db) if env_db else ENV_DB
    else:
        vaults = _vaults(data)
        db_raw = env_db or data.get("db")
        db = _path(db_raw) if db_raw else DEFAULT_DB

    index = data.get("index", {})
    search = data.get("search", {})
    recall = data.get("recall", {})
    min_similarity = recall.get("min_similarity", 0.5)
    if isinstance(min_similarity, bool) or not isinstance(min_similarity, int | float) or not 0 <= min_similarity <= 1:
        raise ConfigError(f"reading config: [recall] min_similarity = {min_similarity} must be between 0 and 1")
    return Config(
        vaults=vaults,
        db=db,
        exclude=list(index.get("exclude", DEFAULT_EXCLUDE)),
        default_limit=int(search.get("default_limit", 8)),
        recall_enabled=bool(recall.get("enabled", True)),
        min_similarity=float(min_similarity),
    )


def _parse(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        message = f"reading config: {path}: {e}"
        line = TOML_LINE.search(str(e))
        if line and ":\\" in text.splitlines()[int(line.group(1)) - 1]:
            message += "; use single quotes around Windows paths"
        raise ConfigError(message) from e


def _vaults(data: dict) -> list[VaultConfig]:
    if "vault" in data and "vaults" in data:
        raise ConfigError("reading config: found both vault and [[vaults]]; keep only one")
    if "vault" in data:
        return [VaultConfig(DEFAULT_VAULT_NAME, _path(data["vault"]))]
    vaults: list[VaultConfig] = []
    for entry in data.get("vaults", []):
        vault = _vault(entry)
        for other in vaults:
            if vault.name == other.name:
                raise ConfigError(f"reading config: vault name {vault.name!r} is used twice")
            mine, theirs = vault.path.resolve(), other.path.resolve()
            if mine.is_relative_to(theirs) or theirs.is_relative_to(mine):
                raise ConfigError(f"reading config: vault {vault.name!r} overlaps vault {other.name!r}")
        vaults.append(vault)
    return vaults


def _vault(entry: object) -> VaultConfig:
    if not isinstance(entry, dict):
        raise ConfigError(f"reading config: [[vaults]] entry {entry!r} is not a table")
    name = entry.get("name")
    if not isinstance(name, str) or not VAULT_NAME.fullmatch(name):
        raise ConfigError(f"reading config: vault name {name!r} must be lowercase letters, digits, and hyphens")
    if not isinstance(entry.get("path"), str):
        raise ConfigError(f"reading config: vault {name!r} has no path")
    return VaultConfig(
        name=name,
        path=_path(entry["path"]),
        shared=bool(entry.get("shared", False)),
        recall=bool(entry.get("recall", True)),
    )


def _path(raw: str) -> Path:
    return Path(raw).expanduser()
