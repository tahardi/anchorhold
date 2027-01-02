from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from anchorhold import config_file
from anchorhold.config import Config, ConfigError
from anchorhold.eval_data import EvalError
from anchorhold.eval_version import load_version
from anchorhold.vault_config import VaultConfig


@pytest.fixture
def frozen(tmp_path: Path) -> Path:
    folder = tmp_path / "eval"
    (folder / "vaults" / "personal").mkdir(parents=True)
    cfg = Config(
        vaults=[VaultConfig("personal", folder / "vaults" / "personal")],
        db=folder / "index.db",
        min_similarity=0.3,
        recall_notice=False,
    )
    (folder / "config.yaml").write_text(yaml.safe_dump(config_file.to_data(cfg)), encoding="utf-8", newline="")
    return folder


def _settings(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8", newline="")
    return path


@pytest.mark.parametrize(
    "settings, want_similarity",
    [
        pytest.param(None, 0.3, id="frozen"),
        pytest.param("recall:\n  min_similarity: 0.6\n", 0.6, id="override"),
    ],
)
def test_load_version(frozen: Path, tmp_path: Path, settings: str | None, want_similarity: float):
    # given
    path = _settings(tmp_path, settings) if settings else None

    # when
    cfg = load_version(frozen, path)

    # then
    assert cfg.min_similarity == want_similarity
    assert cfg.recall_notice is False
    assert cfg.db == frozen / "index.db"


@pytest.mark.parametrize(
    "case, settings, error, message",
    [
        pytest.param(
            "missing-config", None, EvalError, "reading frozen config: no config.yaml in", id="missing-config"
        ),
        pytest.param(
            "env-set",
            None,
            EvalError,
            "reading frozen config: ANCHORHOLD_VAULT or ANCHORHOLD_DB is set",
            id="env-set",
        ),
        pytest.param(
            "other-section",
            "index:\n  exclude: []\n",
            EvalError,
            "reading settings: only recall settings can change, found 'index'",
            id="other-section",
        ),
        pytest.param(
            "unknown-key",
            "recall:\n  min_simlarity: 0.6\n",
            EvalError,
            "reading settings: unknown recall setting 'min_simlarity'",
            id="unknown-key",
        ),
        pytest.param(
            "not-mapping",
            "recall: 3\n",
            EvalError,
            "reading settings: recall must be a mapping of settings",
            id="not-mapping",
        ),
        pytest.param(
            "bad-value",
            "recall:\n  min_similarity: 2\n",
            ConfigError,
            "must be a number from 0 to 1",
            id="bad-value",
        ),
    ],
)
def test_load_version_errors(
    frozen: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    settings: str | None,
    error: type[Exception],
    message: str,
):
    # given
    if case == "missing-config":
        (frozen / "config.yaml").unlink()
    if case == "env-set":
        monkeypatch.setenv("ANCHORHOLD_DB", str(tmp_path / "other.db"))
    path = _settings(tmp_path, settings) if settings else None

    # when
    with pytest.raises(error) as got:
        load_version(frozen, path)

    # then
    assert message in str(got.value)
