from __future__ import annotations

from pathlib import Path

from . import config as config_mod
from . import config_file
from .config import DEFAULT_DB, Config, ConfigError
from .eval_data import EvalError, frozen_config_path

RECALL_KEYS = tuple(config_file.to_data(Config(vaults=[], db=DEFAULT_DB))["recall"])


def read_settings(path: Path) -> dict:
    data = config_mod._parse(path)
    other = [key for key in data if key != "recall"]
    if other:
        raise EvalError(f"reading settings: only recall settings can change, found {other[0]!r}")
    recall = data.get("recall") or {}
    if not isinstance(recall, dict):
        raise EvalError("reading settings: recall must be a mapping of settings")
    unknown = [key for key in recall if key not in RECALL_KEYS]
    if unknown:
        raise EvalError(f"reading settings: unknown recall setting {unknown[0]!r}")
    return recall


def with_settings(data: dict, recall: dict) -> Config:
    frozen = data.get("recall") or {}
    if not isinstance(frozen, dict):
        raise EvalError("reading frozen config: recall must be a mapping of settings")
    try:
        return config_mod._config({**data, "recall": {**frozen, **recall}})
    except ConfigError as e:
        raise ConfigError(f"reading settings: {e}") from None


def load_version(folder: Path, settings: Path | None = None) -> Config:
    return frozen_version(folder, read_settings(settings) if settings else {})


def frozen_version(folder: Path, recall: dict) -> Config:
    return with_settings(config_mod._parse(frozen_config_path(folder)), recall)
