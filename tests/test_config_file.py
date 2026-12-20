from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from anchorhold import config as config_mod
from anchorhold import config_file
from anchorhold.vault_config import VaultConfig


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    yaml_path, toml_path = tmp_path / "config.yaml", tmp_path / "config.toml"
    monkeypatch.setattr(config_mod, "CONFIG_PATH", yaml_path)
    monkeypatch.setattr(config_mod, "LEGACY_CONFIG_PATH", toml_path)
    return yaml_path, toml_path


def _settings(tmp_path: Path) -> dict:
    return {
        "db": f"{tmp_path.as_posix()}/index.db",
        "vaults": [{"name": "personal", "path": f"{tmp_path.as_posix()}/notes", "shared": False, "recall": True}],
        "index": {"exclude": [".obsidian"]},
        "search": {"default_limit": 8},
        "recall": {"enabled": True, "min_similarity": 0.45, "notice": True, "agents": True},
    }


def test_to_data() -> None:
    # given
    cfg = config_mod.Config(
        vaults=[
            VaultConfig("personal", Path.home() / "notes"),
            VaultConfig("team", Path(Path.home().anchor) / "team", shared=True, recall=False),
        ],
        db=Path.home() / ".local/state/anchorhold/index.db",
    )

    # when
    data = config_file.to_data(cfg)

    # then
    assert data == {
        "db": "~/.local/state/anchorhold/index.db",
        "vaults": [
            {"name": "personal", "path": "~/notes", "shared": False, "recall": True},
            {"name": "team", "path": str(Path(Path.home().anchor) / "team"), "shared": True, "recall": False},
        ],
        "index": {"exclude": config_mod.DEFAULT_EXCLUDE},
        "search": {"default_limit": config_mod.DEFAULT_LIMIT},
        "recall": {
            "enabled": True,
            "min_similarity": config_mod.DEFAULT_MIN_SIMILARITY,
            "notice": True,
            "agents": True,
        },
    }


def _add_vault(data: dict, tmp_path: Path) -> None:
    data["vaults"].append({"name": "team", "path": f"{tmp_path.as_posix()}/team", "shared": True, "recall": True})


def _change_limit(data: dict, tmp_path: Path) -> None:
    data["search"]["default_limit"] = 3


def _change_exclude(data: dict, tmp_path: Path) -> None:
    data["index"]["exclude"] = [".obsidian", "archive"]


def _share_vault(data: dict, tmp_path: Path) -> None:
    data["vaults"][0]["shared"] = True


def _recall_off(data: dict, tmp_path: Path) -> None:
    data["vaults"][0]["recall"] = False


def _move_vault(data: dict, tmp_path: Path) -> None:
    data["vaults"][0]["path"] = f"{tmp_path.as_posix()}/moved"


def _rename_vault(data: dict, tmp_path: Path) -> None:
    data["vaults"][0]["name"] = "home"


def _move_db(data: dict, tmp_path: Path) -> None:
    data["db"] = f"{tmp_path.as_posix()}/other.db"


@pytest.mark.parametrize(
    "change, expected_reindex",
    [
        pytest.param(_add_vault, True, id="add-vault"),
        pytest.param(_change_limit, False, id="change-limit-only"),
        pytest.param(_change_exclude, True, id="change-exclude"),
        pytest.param(_share_vault, False, id="share-vault"),
        pytest.param(_recall_off, False, id="recall-off"),
        pytest.param(_move_vault, True, id="move-vault"),
        pytest.param(_rename_vault, True, id="rename-vault"),
        pytest.param(_move_db, True, id="move-db"),
    ],
)
def test_save(
    tmp_path: Path,
    paths: tuple[Path, Path],
    change: Callable[[dict, Path], None],
    expected_reindex: bool,
) -> None:
    # given
    yaml_path, toml_path = paths
    toml_path.write_text(
        f'db = "{tmp_path.as_posix()}/index.db"\n\n'
        f'[[vaults]]\nname = "personal"\npath = "{tmp_path.as_posix()}/notes"\n\n'
        '[index]\nexclude = [".obsidian"]\n',
        encoding="utf-8",
    )
    first = _settings(tmp_path)
    second = copy.deepcopy(first)
    change(second, tmp_path)

    # when
    first_reindex = config_file.save(first)
    first_yaml = yaml_path.read_text(encoding="utf-8")
    second_reindex = config_file.save(second)

    # then
    assert first_reindex is False
    assert not toml_path.exists()
    assert (tmp_path / "config.toml.bak").is_file()
    assert (tmp_path / "config.yaml.bak").read_text(encoding="utf-8") == first_yaml
    assert yaml.safe_load(yaml_path.read_text(encoding="utf-8")) == second
    assert config_file.to_data(config_mod.load()) == config_file.to_data(config_mod._config(second))
    assert second_reindex is expected_reindex


def _overlapping(tmp_path: Path) -> dict:
    data = _settings(tmp_path)
    data["vaults"].append({"name": "inner", "path": f"{tmp_path.as_posix()}/notes/inner"})
    return data


def _with(key: str, value: object) -> Callable[[Path], dict]:
    def build(tmp_path: Path) -> dict:
        data = _settings(tmp_path)
        data[key] = value
        return data

    return build


def _unknown_key(tmp_path: Path) -> dict:
    data = _settings(tmp_path)
    data["vault_dir"] = "~/notes"
    return data


@pytest.mark.parametrize(
    "build, env, expected",
    [
        pytest.param(_overlapping, {}, "saving config: vault 'inner' overlaps vault 'personal'", id="overlapping"),
        pytest.param(_unknown_key, {}, "saving config: unknown setting 'vault_dir'", id="unknown-key"),
        pytest.param(
            _settings,
            {"ANCHORHOLD_VAULT": "notes"},
            "saving config: ANCHORHOLD_VAULT or ANCHORHOLD_DB is set, so the config file is not in use",
            id="env-vault-set",
        ),
        pytest.param(
            _settings,
            {"ANCHORHOLD_DB": "index.db"},
            "saving config: ANCHORHOLD_VAULT or ANCHORHOLD_DB is set, so the config file is not in use",
            id="env-db-set",
        ),
        pytest.param(
            _with("search", None), {}, "saving config: search must be a mapping of settings", id="empty-search"
        ),
        pytest.param(
            _with("search", {"default_limit": "x"}),
            {},
            "saving config: search.default_limit = x must be a whole number of at least 1",
            id="limit-text",
        ),
        pytest.param(
            _with("index", {"exclude": ".git"}),
            {},
            "saving config: index.exclude must be a list of folder names",
            id="exclude-text",
        ),
    ],
)
def test_save_refuses(
    tmp_path: Path,
    paths: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[Path], dict],
    env: dict[str, str],
    expected: str,
) -> None:
    # given
    yaml_path, toml_path = paths
    yaml_path.write_text("search:\n  default_limit: 5\n", encoding="utf-8")
    toml_path.write_text("[search]\ndefault_limit = 4\n", encoding="utf-8")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    before = sorted((p.name, p.read_bytes()) for p in tmp_path.iterdir())

    # when
    with pytest.raises(config_mod.ConfigError) as caught:
        config_file.save(build(tmp_path))

    # then
    assert str(caught.value) == expected
    assert sorted((p.name, p.read_bytes()) for p in tmp_path.iterdir()) == before


def test_save_keeps_older_toml_backup(tmp_path: Path, paths: tuple[Path, Path]) -> None:
    # given
    _, toml_path = paths
    toml_path.write_text("[search]\ndefault_limit = 4\n", encoding="utf-8")
    older = tmp_path / "config.toml.bak"
    older.write_text("older backup\n", encoding="utf-8")

    # when
    config_file.save(_settings(tmp_path))

    # then
    assert older.read_text(encoding="utf-8") == "older backup\n"
    assert (tmp_path / "config.toml.bak.1").read_text(encoding="utf-8") == "[search]\ndefault_limit = 4\n"
    assert not toml_path.exists()
