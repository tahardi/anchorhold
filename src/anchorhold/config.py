from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .vault_config import VaultConfig

DEFAULT_EXCLUDE = [".obsidian", ".trash", ".git", ".smart-env"]
CONFIG_PATH = Path("~/.config/anchorhold/config.yaml").expanduser()
LEGACY_CONFIG_PATH = Path("~/.config/anchorhold/config.toml").expanduser()
DEFAULT_DB = Path("~/.local/state/anchorhold/index.db").expanduser()
ENV_DB = DEFAULT_DB.parent / "env-index.db"
DEFAULT_LIMIT = 8
DEFAULT_MIN_SIMILARITY = 0.45
DEFAULT_VAULT_NAME = "personal"
NO_PRIVATE_VAULT = "no private vault configured"
VAULT_KEYS = {"name", "path", "shared", "recall"}
VAULT_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
TOML_LINE = re.compile(r"at line (\d+)")


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    vaults: list[VaultConfig]
    db: Path
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    default_limit: int = DEFAULT_LIMIT
    recall_enabled: bool = True
    min_similarity: float = DEFAULT_MIN_SIMILARITY
    recall_notice: bool = True
    recall_agents: bool = True

    def vault(self, name: str) -> VaultConfig | None:
        return next((v for v in self.vaults if v.name == name), None)

    def write_vault(self) -> VaultConfig | None:
        return next((v for v in self.vaults if not v.shared), None)


def load(config_path: Path | None = None) -> Config:
    path = config_path or (CONFIG_PATH if CONFIG_PATH.is_file() else LEGACY_CONFIG_PATH)
    data: dict = {}
    if path.is_file():
        data = _parse(path)
    try:
        return _config(data)
    except ConfigError as e:
        raise ConfigError(f"reading config: {path}: {e}") from None


def _parse(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".toml":
        return _parse_toml(path, text)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ConfigError(f"reading config: {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"reading config: {path}: expected a mapping of settings")
    return data


def _parse_toml(path: Path, text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        message = f"reading config: {path}: {e}"
        line = TOML_LINE.search(str(e))
        if line and ":\\" in text.split("\n")[int(line.group(1)) - 1]:
            message += "; use single quotes around Windows paths"
        raise ConfigError(message) from e


def _config(data: dict) -> Config:
    env_vault = os.environ.get("ANCHORHOLD_VAULT")
    env_db = os.environ.get("ANCHORHOLD_DB")
    if env_vault:
        vaults = [VaultConfig(DEFAULT_VAULT_NAME, _path(env_vault))]
        db = _path(env_db) if env_db else ENV_DB
    else:
        vaults = _vaults(data)
        if env_db:
            db = _path(env_db)
        elif "db" in data:
            db = _path(_text(data["db"], "db"))
        else:
            db = DEFAULT_DB

    for v in vaults:
        if db.resolve().is_relative_to(v.path.resolve()):
            raise ConfigError(f"db {db} is inside vault {v.name!r}; move it outside every vault")

    index = _section(data, "index")
    search = _section(data, "search")
    recall = _section(data, "recall")
    min_similarity = recall.get("min_similarity", DEFAULT_MIN_SIMILARITY)
    if isinstance(min_similarity, bool) or not isinstance(min_similarity, int | float) or not 0 <= min_similarity <= 1:
        raise ConfigError(f"recall.min_similarity = {min_similarity} must be a number from 0 to 1")
    exclude = index.get("exclude", DEFAULT_EXCLUDE)
    if not isinstance(exclude, list) or not all(isinstance(e, str) for e in exclude):
        raise ConfigError("index.exclude must be a list of folder names")
    default_limit = search.get("default_limit", DEFAULT_LIMIT)
    if isinstance(default_limit, bool) or not isinstance(default_limit, int) or default_limit < 1:
        raise ConfigError(f"search.default_limit = {default_limit!r} must be a whole number of at least 1")
    return Config(
        vaults=vaults,
        db=db,
        exclude=list(exclude),
        default_limit=default_limit,
        recall_enabled=_flag(recall, "enabled", True, "recall"),
        min_similarity=float(min_similarity),
        recall_notice=_flag(recall, "notice", True, "recall"),
        recall_agents=_flag(recall, "agents", True, "recall"),
    )


def _section(data: dict, key: str) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a mapping of settings")
    return value


def _vaults(data: dict) -> list[VaultConfig]:
    if "vault" in data and "vaults" in data:
        raise ConfigError("found both vault and vaults; keep only one")
    if "vault" in data:
        return [VaultConfig(DEFAULT_VAULT_NAME, _path(_text(data["vault"], "vault")))]
    entries = data.get("vaults", [])
    if not isinstance(entries, list):
        raise ConfigError("vaults must be a list of vault entries")
    vaults: list[VaultConfig] = []
    for entry in entries:
        vault = _vault(entry)
        for other in vaults:
            if vault.name == other.name:
                raise ConfigError(f"vault name {vault.name!r} is used twice")
            mine, theirs = vault.path.resolve(), other.path.resolve()
            if mine.is_relative_to(theirs) or theirs.is_relative_to(mine):
                raise ConfigError(f"vault {vault.name!r} overlaps vault {other.name!r}")
        vaults.append(vault)
    return vaults


def _vault(entry: object) -> VaultConfig:
    if not isinstance(entry, dict):
        raise ConfigError(f"vault entry {entry!r} is not a mapping")
    if "name" not in entry:
        raise ConfigError("a vault entry has no name")
    name = entry["name"]
    if not isinstance(name, str) or not VAULT_NAME.fullmatch(name):
        raise ConfigError(f"vault name {name!r} must be lowercase letters, digits, and hyphens")
    unknown = sorted(entry.keys() - VAULT_KEYS)
    if unknown:
        raise ConfigError(f"vault {name!r} has unknown setting {unknown[0]!r}")
    if not isinstance(entry.get("path"), str) or not entry["path"]:
        raise ConfigError(f"vault {name!r} has no path")
    where = f"vault {name!r}"
    return VaultConfig(
        name=name,
        path=_path(entry["path"]),
        shared=_flag(entry, "shared", False, where),
        recall=_flag(entry, "recall", True, where),
    )


def _flag(table: dict, key: str, default: bool, where: str) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{where} {key} = {value!r} must be true or false")
    return value


def _text(value: object, key: str) -> str:
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{key} = {value!r} must be a non-empty path")
    return value


def _path(raw: str) -> Path:
    return Path(raw).expanduser()
