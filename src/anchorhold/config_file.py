from __future__ import annotations

import os
import shutil
from pathlib import Path

import yaml

from . import config as config_mod
from .config import Config, ConfigError

TOP_LEVEL_KEYS = ("db", "vaults", "index", "search", "recall")


def to_data(cfg: Config) -> dict:
    return {
        "db": _home_path(cfg.db),
        "vaults": [
            {"name": v.name, "path": _home_path(v.path), "shared": v.shared, "recall": v.recall} for v in cfg.vaults
        ],
        "index": {"exclude": list(cfg.exclude)},
        "search": {"default_limit": cfg.default_limit},
        "recall": {
            "enabled": cfg.recall_enabled,
            "min_similarity": cfg.min_similarity,
            "notice": cfg.recall_notice,
            "agents": cfg.recall_agents,
        },
    }


def save(data: dict, path: Path | None = None) -> bool:
    if os.environ.get("ANCHORHOLD_VAULT") or os.environ.get("ANCHORHOLD_DB"):
        raise ConfigError("saving config: ANCHORHOLD_VAULT or ANCHORHOLD_DB is set, so the config file is not in use")
    unknown = [key for key in data if key not in TOP_LEVEL_KEYS]
    if unknown:
        raise ConfigError(f"saving config: unknown setting {unknown[0]!r}")
    try:
        new = config_mod._config(data)
    except ConfigError as e:
        raise ConfigError(f"saving config: {e}") from None

    path = path or config_mod.CONFIG_PATH
    legacy = path.with_suffix(".toml")
    reindex = _needs_reindex(path if path.is_file() else legacy, new)

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as f:
        yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)
    if path.is_file():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    os.replace(temp, path)
    if legacy.is_file():
        os.replace(legacy, _free_backup(legacy))
    return reindex


def _free_backup(path: Path) -> Path:
    backup = path.with_name(path.name + ".bak")
    n = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.bak.{n}")
        n += 1
    return backup


def _needs_reindex(previous_path: Path, new: Config) -> bool:
    try:
        old = config_mod.load(previous_path)
    except ConfigError:
        return True
    return _index_inputs(old) != _index_inputs(new)


def _index_inputs(cfg: Config) -> tuple[set[tuple[str, Path]], list[str], Path]:
    return {(v.name, v.path) for v in cfg.vaults}, list(cfg.exclude), cfg.db


def _home_path(path: Path) -> str:
    home = Path.home()
    if path == home:
        return "~"
    if path.is_relative_to(home):
        return "~/" + path.relative_to(home).as_posix()
    return str(path)
