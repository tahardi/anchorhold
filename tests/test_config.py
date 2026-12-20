from __future__ import annotations

import os
from pathlib import Path

import pytest

from anchorhold import config as config_mod
from anchorhold.vault_config import VaultConfig


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    return monkeypatch


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b"[search]\ndefault_limit = 3\n", id="no-bom"),
        pytest.param(b"\xef\xbb\xbf[search]\ndefault_limit = 3\n", id="utf8-bom"),
    ],
)
def test_load_reads_config_with_or_without_bom(
    tmp_path: Path,
    clean_env: pytest.MonkeyPatch,
    raw: bytes,
) -> None:
    # given
    path = tmp_path / "config.toml"
    path.write_bytes(raw)

    # when
    cfg = config_mod.load(path)

    # then
    assert cfg.default_limit == 3


TWO_VAULTS = """
db = "{tmp}/index.db"

[[vaults]]
name = "personal"
path = "{tmp}/notes"

[[vaults]]
name = "shared"
path = "{tmp}/shared-notes"
shared = true
recall = false
"""


@pytest.mark.parametrize(
    "toml, env, expected_vaults, expected_db, expected_recall",
    [
        pytest.param(
            TWO_VAULTS,
            {},
            [
                VaultConfig("personal", Path("{tmp}/notes")),
                VaultConfig("shared", Path("{tmp}/shared-notes"), shared=True, recall=False),
            ],
            Path("{tmp}/index.db"),
            (True, 0.45, True, True),
            id="two-vaults-in-order-with-defaults",
        ),
        pytest.param(
            'vault = "~/notes"\n',
            {},
            [VaultConfig("personal", Path("~/notes").expanduser())],
            config_mod.DEFAULT_DB,
            (True, 0.45, True, True),
            id="single-vault-setting-is-private-personal",
        ),
        pytest.param(
            TWO_VAULTS,
            {"ANCHORHOLD_VAULT": "{tmp}/one-off"},
            [VaultConfig("personal", Path("{tmp}/one-off"))],
            config_mod.DEFAULT_DB.parent / "env-index.db",
            (True, 0.45, True, True),
            id="env-vault-replaces-vaults-and-uses-own-index",
        ),
        pytest.param(
            TWO_VAULTS,
            {"ANCHORHOLD_VAULT": "{tmp}/one-off", "ANCHORHOLD_DB": "{tmp}/one-off.db"},
            [VaultConfig("personal", Path("{tmp}/one-off"))],
            Path("{tmp}/one-off.db"),
            (True, 0.45, True, True),
            id="env-vault-with-env-db",
        ),
        pytest.param(
            None,
            {},
            [],
            config_mod.DEFAULT_DB,
            (True, 0.45, True, True),
            id="no-file-no-vaults",
        ),
        pytest.param(
            TWO_VAULTS,
            {"ANCHORHOLD_DB": "{tmp}/other.db"},
            [
                VaultConfig("personal", Path("{tmp}/notes")),
                VaultConfig("shared", Path("{tmp}/shared-notes"), shared=True, recall=False),
            ],
            Path("{tmp}/other.db"),
            (True, 0.45, True, True),
            id="env-db-keeps-configured-vaults",
        ),
        pytest.param(
            "[recall]\nmin_similarity = 0\n",
            {},
            [],
            config_mod.DEFAULT_DB,
            (True, 0.0, True, True),
            id="similarity-zero",
        ),
        pytest.param(
            "[recall]\nmin_similarity = 1\n",
            {},
            [],
            config_mod.DEFAULT_DB,
            (True, 1.0, True, True),
            id="similarity-one",
        ),
        pytest.param(
            "[recall]\nenabled = false\nmin_similarity = 0.7\nnotice = false\nagents = false\n",
            {},
            [],
            config_mod.DEFAULT_DB,
            (False, 0.7, False, False),
            id="recall-section",
        ),
    ],
)
def test_load_vaults(
    tmp_path: Path,
    clean_env: pytest.MonkeyPatch,
    toml: str | None,
    env: dict[str, str],
    expected_vaults: list[VaultConfig],
    expected_db: Path,
    expected_recall: tuple[bool, float, bool, bool],
) -> None:
    # given
    tmp = tmp_path.as_posix()
    path = tmp_path / "config.toml"
    if toml is not None:
        path.write_text(toml.format(tmp=tmp), encoding="utf-8")
    for key, value in env.items():
        clean_env.setenv(key, value.format(tmp=tmp))

    # when
    cfg = config_mod.load(path)

    # then
    assert cfg.vaults == [
        VaultConfig(v.name, Path(str(v.path).format(tmp=tmp)), shared=v.shared, recall=v.recall)
        for v in expected_vaults
    ]
    assert cfg.db == Path(str(expected_db).format(tmp=tmp))
    assert (cfg.recall_enabled, cfg.min_similarity, cfg.recall_notice, cfg.recall_agents) == expected_recall


def _symlinked_twice(tmp_path: Path) -> str:
    real = tmp_path / "real"
    real.mkdir()
    try:
        os.symlink(real, tmp_path / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symbolic links here")
    return _vaults(("a", "real"), ("b", "link"))


def _vaults(*entries: tuple[str, str]) -> str:
    return "".join(f'[[vaults]]\nname = "{name}"\npath = "{{tmp}}/{path}"\n\n' for name, path in entries)


@pytest.mark.parametrize(
    "toml, expected, unexpected",
    [
        pytest.param(
            'vault = "{tmp}/old"\n\n' + _vaults(("personal", "new")),
            "found both vault and vaults",
            None,
            id="both-vault-and-vaults",
        ),
        pytest.param(_vaults(("notes", "a"), ("notes", "b")), "'notes'", None, id="repeated-name"),
        pytest.param(_vaults(("My Notes", "a")), "'My Notes'", None, id="bad-name"),
        pytest.param('[[vaults]]\npath = "a"\n', "a vault entry has no name", None, id="missing-name"),
        pytest.param('[[vaults]]\nname = "notes"\n', "'notes'", None, id="missing-path"),
        pytest.param('[[vaults]]\nname = "notes"\npath = ""\n', "'notes'", None, id="empty-path"),
        pytest.param('vaults = ["a"]\n', "vault entry 'a' is not a mapping", None, id="vault-entry-not-table"),
        pytest.param(
            '[vaults]\nname = "notes"\n', "vaults must be a list of vault entries", None, id="vaults-single-brackets"
        ),
        pytest.param('vaults = "ab"\n', "vaults must be a list of vault entries", None, id="vaults-text"),
        pytest.param("vault = 5\n", "vault = 5", None, id="vault-not-text"),
        pytest.param("db = 5\n", "db = 5", None, id="db-not-text"),
        pytest.param(_vaults(("notes", "a")) + 'shared = "false"\n', "shared", None, id="shared-not-boolean"),
        pytest.param(_vaults(("notes", "a")) + 'recall = "no"\n', "recall", None, id="recall-not-boolean"),
        pytest.param(_vaults(("notes", "a")) + "shraed = true\n", "shraed", None, id="unknown-vault-key"),
        pytest.param('[recall]\nenabled = "yes"\n', "enabled", None, id="recall-enabled-not-boolean"),
        pytest.param('[recall]\nnotice = "no"\n', "notice", None, id="recall-notice-not-boolean"),
        pytest.param('[recall]\nagents = "no"\n', "agents", None, id="recall-agents-not-boolean"),
        pytest.param(_vaults(("outer", "notes"), ("inner", "notes/shared")), "'inner'", None, id="nested-vaults"),
        pytest.param(
            'db = "{tmp}/notes/.index/index.db"\n' + _vaults(("notes", "notes")),
            "inside vault 'notes'",
            None,
            id="db-inside-vault",
        ),
        pytest.param(
            'db = "{tmp}/notes/index.db"\nvault = "{tmp}/notes"\n',
            "inside vault 'personal'",
            None,
            id="db-inside-single-vault",
        ),
        pytest.param(_symlinked_twice, "'b'", None, id="same-folder-through-symlink"),
        pytest.param(
            'vault = "C:\\Users\\you\\notes"\n',
            "use single quotes around Windows paths",
            None,
            id="invalid-toml-windows-path",
        ),
        pytest.param(
            '# note\u2028more\nvault = "C:\\Users\\you\\notes"\n',
            "use single quotes around Windows paths",
            None,
            id="invalid-toml-windows-path-after-unicode-line-separator",
        ),
        pytest.param('vault = "unclosed\n', "line 1", "single quotes", id="invalid-toml"),
        pytest.param("[recall]\nmin_similarity = 2\n", "recall.min_similarity = 2", None, id="similarity-above-one"),
        pytest.param("[recall]\nmin_similarity = -0.1\n", "min_similarity = -0.1", None, id="similarity-negative"),
        pytest.param("[recall]\nmin_similarity = true\n", "min_similarity = True", None, id="similarity-boolean"),
        pytest.param('[recall]\nmin_similarity = "high"\n', "min_similarity = high", None, id="similarity-text"),
    ],
)
def test_load_rejects(
    tmp_path: Path,
    clean_env: pytest.MonkeyPatch,
    toml,
    expected: str,
    unexpected: str | None,
) -> None:
    # given
    text = toml(tmp_path) if callable(toml) else toml
    path = tmp_path / "config.toml"
    path.write_text(text.replace("{tmp}", tmp_path.as_posix()), encoding="utf-8")

    # when
    with pytest.raises(config_mod.ConfigError) as caught:
        config_mod.load(path)

    # then
    message = str(caught.value)
    assert message.startswith(f"reading config: {path}:")
    assert expected in message
    assert unexpected is None or unexpected not in message


def test_Config_vault(tmp_path: Path) -> None:
    # given
    personal = VaultConfig("personal", tmp_path / "notes")
    cfg = config_mod.Config(vaults=[personal], db=tmp_path / "index.db")

    # when
    found, missing = cfg.vault("personal"), cfg.vault("other")

    # then
    assert (found, missing) == (personal, None)


@pytest.mark.parametrize(
    "vaults, expected",
    [
        pytest.param([("team", True), ("personal", False), ("work", False)], "personal", id="first-private"),
        pytest.param([("team", True)], None, id="all-shared"),
        pytest.param([], None, id="no-vaults"),
    ],
)
def test_Config_write_vault(tmp_path: Path, vaults: list[tuple[str, bool]], expected: str | None) -> None:
    # given
    cfg = config_mod.Config(
        vaults=[VaultConfig(name, tmp_path / name, shared=shared) for name, shared in vaults],
        db=tmp_path / "index.db",
    )

    # when
    found = cfg.write_vault()

    # then
    assert (found.name if found else None) == expected


TWO_VAULTS_YAML = """
db: "{tmp}/index.db"
vaults:
  - name: personal
    path: "{tmp}/notes"
  - name: shared
    path: "{tmp}/shared-notes"
    shared: true
    recall: false
"""


@pytest.mark.parametrize(
    "raw, expected_vaults, expected_db",
    [
        pytest.param(
            TWO_VAULTS_YAML.encode(),
            [
                VaultConfig("personal", Path("{tmp}/notes")),
                VaultConfig("shared", Path("{tmp}/shared-notes"), shared=True, recall=False),
            ],
            Path("{tmp}/index.db"),
            id="two-vaults",
        ),
        pytest.param(
            b"\xef\xbb\xbf" + TWO_VAULTS_YAML.encode(),
            [
                VaultConfig("personal", Path("{tmp}/notes")),
                VaultConfig("shared", Path("{tmp}/shared-notes"), shared=True, recall=False),
            ],
            Path("{tmp}/index.db"),
            id="utf8-bom",
        ),
        pytest.param(
            b"vaults:\n  - name: personal\n    path: 'C:\\Users\\demo\\notes'\n",
            [VaultConfig("personal", Path("C:\\Users\\demo\\notes"))],
            config_mod.DEFAULT_DB,
            id="windows-path-in-single-quotes",
        ),
    ],
)
def test_load_yaml(
    tmp_path: Path,
    clean_env: pytest.MonkeyPatch,
    raw: bytes,
    expected_vaults: list[VaultConfig],
    expected_db: Path,
) -> None:
    # given
    tmp = tmp_path.as_posix()
    path = tmp_path / "config.yaml"
    path.write_bytes(raw.replace(b"{tmp}", tmp.encode()))

    # when
    cfg = config_mod.load(path)

    # then
    assert cfg.vaults == [
        VaultConfig(v.name, Path(str(v.path).format(tmp=tmp)), shared=v.shared, recall=v.recall)
        for v in expected_vaults
    ]
    assert cfg.db == Path(str(expected_db).format(tmp=tmp))


@pytest.mark.parametrize(
    "text, expected",
    [
        pytest.param("vaults: [unclosed\n", "while parsing a flow sequence", id="invalid-yaml"),
        pytest.param("", "expected a mapping of settings", id="empty"),
        pytest.param("- a\n- b\n", "expected a mapping of settings", id="not-a-mapping"),
        pytest.param("search:\n", "search must be a mapping of settings", id="bare-section"),
        pytest.param("index:\n  exclude: .git\n", "index.exclude must be a list of folder names", id="exclude-text"),
        pytest.param("index:\n  exclude: [1]\n", "index.exclude must be a list of folder names", id="exclude-number"),
        pytest.param(
            "search:\n  default_limit: many\n",
            "search.default_limit = many must be a whole number of at least 1",
            id="limit-text",
        ),
        pytest.param(
            "search:\n  default_limit: 0\n",
            "search.default_limit = 0 must be a whole number of at least 1",
            id="limit-zero",
        ),
        pytest.param(
            "search:\n  default_limit: true\n",
            "search.default_limit = True must be a whole number of at least 1",
            id="limit-boolean",
        ),
    ],
)
def test_load_yaml_rejects(tmp_path: Path, clean_env: pytest.MonkeyPatch, text: str, expected: str) -> None:
    # given
    path = tmp_path / "config.yml"
    path.write_text(text, encoding="utf-8")

    # when
    with pytest.raises(config_mod.ConfigError) as caught:
        config_mod.load(path)

    # then
    message = str(caught.value)
    assert message.startswith(f"reading config: {path}:")
    assert expected in message


@pytest.mark.parametrize(
    "files, expected_limit",
    [
        pytest.param({"config.toml": "[search]\ndefault_limit = 3\n"}, 3, id="only-toml"),
        pytest.param(
            {"config.toml": "[search]\ndefault_limit = 3\n", "config.yaml": "search:\n  default_limit: 5\n"},
            5,
            id="yaml-wins",
        ),
        pytest.param({}, config_mod.DEFAULT_LIMIT, id="neither"),
    ],
)
def test_load_default_path(
    tmp_path: Path,
    clean_env: pytest.MonkeyPatch,
    files: dict[str, str],
    expected_limit: int,
) -> None:
    # given
    clean_env.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.yaml")
    clean_env.setattr(config_mod, "LEGACY_CONFIG_PATH", tmp_path / "config.toml")
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")

    # when
    cfg = config_mod.load()

    # then
    assert cfg.default_limit == expected_limit
