from __future__ import annotations

import argparse
import io
import json
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from filelock import FileLock

from anchorhold import cli, config_file, indexer
from anchorhold import config as config_mod
from anchorhold import db as db_mod
from anchorhold.index_lock import index_lock
from anchorhold.indexer import IndexStats
from anchorhold.watch_lock import lock_path


@pytest.mark.parametrize(
    "raw, expected",
    [
        pytest.param(b"x" * 1_000, b"x" * 1_000, id="exactly-at-limit-untouched"),
        pytest.param(b"s" * 1_500 + b"e" * 500, b"e" * 500, id="keeps-last-half"),
        pytest.param(
            b"\xff\xfe" + b"s" * 1_000 + b"e" * 500,
            b"e" * 500,
            id="not-utf8-keeps-last-half",
        ),
        pytest.param(
            b"s" * 1_500 + b"e" * 400,
            b"s" * 100 + b"e" * 400,
            id="tail-mixes-start-and-end",
        ),
    ],
)
def test_truncate_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: bytes,
    expected: bytes,
) -> None:
    # given
    monkeypatch.setattr(cli, "MAX_LOG_BYTES", 1_000)
    log = tmp_path / "cron.log"
    log.write_bytes(raw)

    # when
    cli._truncate_log(log)

    # then
    assert log.read_bytes() == expected


def test_truncate_log_missing_file(tmp_path: Path) -> None:
    # given
    log = tmp_path / "missing.log"

    # when
    cli._truncate_log(log)

    # then
    assert not log.exists()


def test_use_utf8_output() -> None:
    # given
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252")

    # when
    cli._use_utf8(stream)
    stream.write("note — title ☃")
    stream.flush()

    # then
    assert buffer.getvalue().decode("utf-8") == "note — title ☃"


def test_use_utf8_without_reconfigure() -> None:
    # given
    stream = io.StringIO()

    # when
    cli._use_utf8(stream)

    # then
    assert stream.getvalue() == ""


def test_use_utf8_input() -> None:
    # given
    text = "note — title ☃"
    stream = io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="cp1252")

    # when
    cli._use_utf8(stream)

    # then
    assert stream.read() == text


@pytest.fixture
def index_env(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(cli, "MAX_LOG_BYTES", 1_000)
    monkeypatch.setenv("ANCHORHOLD_VAULT", str(tmp_path))
    monkeypatch.setenv("ANCHORHOLD_DB", str(tmp_path_factory.mktemp("state") / "index.db"))
    monkeypatch.setattr(cli, "LOG_PATH", tmp_path / "default.log")
    return tmp_path


@pytest.mark.parametrize(
    "existing, stats, extra_args, expected_log",
    [
        pytest.param(
            b"old line\n",
            IndexStats(added=1),
            [],
            lambda text: text.startswith("old line\n") and "indexed: +1" in text,
            id="appends-after-existing-lines",
        ),
        pytest.param(
            None,
            IndexStats(added=2),
            [],
            lambda text: "indexed: +2" in text,
            id="creates-missing-log",
        ),
        pytest.param(
            b"x" * 3_000,
            IndexStats(added=1),
            [],
            lambda text: len(text) < 1_000 and "indexed: +1" in text,
            id="trims-oversized-log-first",
        ),
        pytest.param(
            b"old line\n",
            IndexStats(warnings=["model unavailable"]),
            ["--quiet"],
            lambda text: "warning: model unavailable" in text,
            id="warnings-go-to-log",
        ),
        pytest.param(
            b"old line\n",
            IndexStats(),
            ["--quiet"],
            lambda text: text == "old line\n",
            id="quiet-no-work-adds-nothing",
        ),
    ],
)
def test_index_log_option(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    existing: bytes | None,
    stats: IndexStats,
    extra_args: list[str],
    expected_log: Callable[[str], bool],
) -> None:
    # given
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: stats)
    log = index_env / "cron.log"
    if existing is not None:
        log.write_bytes(existing)

    # when
    code = cli.main(["index", *extra_args, "--log", str(log)])

    # then
    captured = capsys.readouterr()
    assert code == 0
    assert expected_log(log.read_bytes().decode("utf-8"))
    assert (captured.out, captured.err) == ("", "")


def test_index_log_option_creates_folder(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # given
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: IndexStats(added=1))
    log = index_env / "new" / "folder" / "cron.log"

    # when
    code = cli.main(["index", "--log", str(log)])

    # then
    assert code == 0
    assert "indexed: +1" in log.read_text(encoding="utf-8")


def test_index_log_option_records_failure(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    def fail(*args: object, **kwargs: object) -> IndexStats:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(indexer, "run", fail)
    log = index_env / "cron.log"

    # when
    code = cli.main(["index", "--log", str(log)])

    # then
    assert code == 1
    assert "database is locked" in log.read_text(encoding="utf-8")
    assert capsys.readouterr().err == ""


def test_index_without_log_trims_default_log(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: IndexStats(added=1))
    default_log = index_env / "default.log"
    default_log.write_bytes(b"x" * 3_000)

    # when
    code = cli.main(["index"])

    # then
    assert code == 0
    assert "indexed: +1" in capsys.readouterr().out
    assert len(default_log.read_bytes()) < 1_000


def test_write_reads_piped_utf8(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # given
    text = "note — title ☃"
    stdin = io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: IndexStats())

    # when
    code = cli.main(["write", "piped", "--no-index"])

    # then
    assert code == 0
    assert (index_env / "piped.md").read_bytes() == text.encode("utf-8")


def test_write_strips_bom_from_piped_text(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # given
    piped = b"\xef\xbb\xbf---\ntitle: T\n---\nbody\n"
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(piped), encoding="cp1252"))

    # when
    code = cli.main(["write", "piped", "--no-index"])

    # then
    assert code == 0
    assert (index_env / "piped.md").read_bytes() == b"---\ntitle: T\n---\nbody\n"


def test_write_refuses_piped_text_that_is_not_utf8(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    (index_env / "keep.md").write_bytes(b"good note\n")
    stdin = io.TextIOWrapper(io.BytesIO(b"caf\xe9 note"), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", stdin)

    # when
    code = cli.main(["write", "keep", "--overwrite", "--no-index"])

    # then
    assert code == 1
    assert "UTF-8" in capsys.readouterr().err
    assert (index_env / "keep.md").read_bytes() == b"good note\n"


def test_main_switches_output_to_utf8(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # given
    monkeypatch.chdir(index_env)
    out = io.BytesIO()
    err = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(err, encoding="cp1252"))

    # when
    created = cli.main(["write", "☃ note", "--content", "x", "--no-index"])
    refused = cli.main(["index", "--log", "☃.md"])
    sys.stdout.flush()
    sys.stderr.flush()

    # then
    assert (created, refused) == (0, 2)
    assert "☃ note" in out.getvalue().decode("utf-8")
    assert "☃.md" in err.getvalue().decode("utf-8")


def test_index_log_option_refuses_path_without_log_suffix(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: IndexStats(added=1))
    note = index_env / "note.md"
    note.write_bytes(b"x" * 3_000)

    # when
    code = cli.main(["index", "--log", str(note)])

    # then
    assert code == 2
    assert ".log" in capsys.readouterr().err
    assert note.read_bytes() == b"x" * 3_000


def test_index_log_option_expands_home(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # given
    monkeypatch.setenv("HOME", str(index_env))
    monkeypatch.setenv("USERPROFILE", str(index_env))
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: IndexStats(added=1))
    monkeypatch.chdir(index_env)

    # when
    code = cli.main(["index", "--log", "~/home.log"])

    # then
    assert code == 0
    assert "indexed: +1" in (index_env / "home.log").read_text(encoding="utf-8")
    assert not (index_env / "~").exists()


def test_index_log_option_records_config_error(
    index_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    bad_config = index_env / "config.toml"
    bad_config.write_text('vault = "C:\\Users\\you\\v"\n', encoding="utf-8")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", bad_config)
    log = index_env / "cron.log"

    # when
    code = cli.main(["index", "--quiet", "--log", str(log)])

    # then
    assert code == 2
    assert "use single quotes around Windows paths" in log.read_text(encoding="utf-8")
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("command", [["index"], ["search", "tea"], ["get", "recipes.md"], ["status"], ["write", "x"]])
def test_main_reports_config_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    # given
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.setenv("ANCHORHOLD_DB", str(tmp_path / "index.db"))
    bad_config = tmp_path / "config.toml"
    bad_config.write_text('[[vaults]]\nname = "My Notes"\npath = "notes"\n', encoding="utf-8")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", bad_config)

    # when
    code = cli.main(command)

    # then
    assert code == 2
    assert capsys.readouterr().err.startswith(f"reading config: {bad_config}: vault name 'My Notes'")


def test_get_unconfigured_vault(
    conn,
    config,
    embedder,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    indexer.run(conn, config, embedder=embedder)
    shared_only = vault.parent / "config.toml"
    shared_only.write_text(
        f'[[vaults]]\nname = "team"\npath = "{vault.as_posix()}"\nshared = true\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config_mod, "CONFIG_PATH", shared_only)
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.setenv("ANCHORHOLD_DB", str(config.db))
    capsys.readouterr()

    # when
    code = cli.main(["get", "recipes.md"])

    # then
    assert code == 1
    assert capsys.readouterr().err == "reading note: no vault named: personal\n"


@pytest.mark.parametrize("command", [["index"], ["search", "tea"], ["get", "recipes.md"], ["status"]])
def test_main_reports_rebuild_error(
    config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    # given
    def refuse(path):
        raise db_mod.RebuildError("rebuilding index: sqlite-vec did not load")

    monkeypatch.setenv("ANCHORHOLD_VAULT", str(config.vaults[0].path))
    monkeypatch.setenv("ANCHORHOLD_DB", str(config.db))
    monkeypatch.setattr(db_mod, "connect", refuse)

    # when
    code = cli.main(command)

    # then
    assert code == 2
    assert capsys.readouterr().err == "rebuilding index: sqlite-vec did not load\n"


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_get_shared_vault(
    conn,
    shared_config,
    embedder,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
) -> None:
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    lines = []
    for v in shared_config.vaults:
        lines.append(f'[[vaults]]\nname = "{v.name}"\npath = "{v.path.as_posix()}"\nshared = {str(v.shared).lower()}\n')
    config_file = tmp_path / "two-vaults.toml"
    config_file.write_text("\n".join(lines), encoding="utf-8")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", config_file)
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.setenv("ANCHORHOLD_DB", str(shared_config.db))
    capsys.readouterr()

    # when
    code = cli.main(["get", "plans.md", *flags])

    # then
    assert code == 0
    assert "visit the lake in spring" in capsys.readouterr().out


@pytest.mark.parametrize(
    "path, vault, out, err, code",
    [
        pytest.param(
            "ideas.md",
            None,
            "",
            "reading note: several notes match, pass vault:\npersonal: ideas.md\nshared: ideas.md" + "\n",
            1,
            id="ambiguous",
        ),
        pytest.param(
            "ideas.md", "shared", "# Ideas  (shared:ideas.md)\n# Ideas\n\npaint the fence blue\n", "", 0, id="named"
        ),
        pytest.param("ideas.md", "work", "", "reading note: no vault named: work\n", 1, id="unknown"),
        pytest.param("plans.md", "personal", "", "reading note: note not found: plans.md\n", 1, id="other-vault"),
    ],
)
def test_cmd_get_vault(
    conn,
    shared_config,
    embedder,
    capsys: pytest.CaptureFixture[str],
    path: str,
    vault: str | None,
    out: str,
    err: str,
    code: int,
) -> None:
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    capsys.readouterr()
    args = argparse.Namespace(path=path, heading=None, json=False, vault=vault)

    # when
    got = cli._cmd_get(conn, shared_config, args)

    # then
    captured = capsys.readouterr()
    assert (got, captured.out, captured.err) == (code, out, err)


def test_cmd_get_json_names_vault(conn, shared_config, embedder, capsys: pytest.CaptureFixture[str]) -> None:
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    args = argparse.Namespace(path="ideas.md", heading=None, json=True, vault="shared")

    # when
    code = cli._cmd_get(conn, shared_config, args)

    # then
    got = json.loads(capsys.readouterr().out)
    assert code == 0
    assert (got["vault"], got["path"]) == ("shared", "ideas.md")


@pytest.mark.parametrize(
    "heading, want",
    [
        ("Page 1", ["", "Page 1"]),
        ("Pag", ["", "Page 1", "Page 10"]),
        (None, ["", "Page 1", "Page 10"]),
    ],
)
def test_cmd_get_json_heading_match(vault: Path, embedder, conn, config, capsys, heading, want):
    # given
    (vault / "pages.md").write_text("intro\n\n# Page 1\n\none\n\n# Page 10\n\nten\n", encoding="utf-8")
    indexer.run(conn, config, embedder=embedder)
    args = argparse.Namespace(path="pages.md", heading=heading, json=True, vault=None)

    # when
    code = cli._cmd_get(conn, config, args)

    # then
    got = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [s["heading"] for s in got["sections"]] == want


@pytest.fixture
def two_vault_env(shared_config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    lines = [
        f'[[vaults]]\nname = "{v.name}"\npath = "{v.path.as_posix()}"\nshared = {str(v.shared).lower()}\n'
        for v in shared_config.vaults
    ]
    config_file = tmp_path / "two-vaults.toml"
    config_file.write_text("\n".join(lines), encoding="utf-8")
    monkeypatch.setattr(config_mod, "CONFIG_PATH", config_file)
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.setenv("ANCHORHOLD_DB", str(shared_config.db))
    return shared_config


@pytest.mark.parametrize(
    "flags, out, err, code, written",
    [
        pytest.param([], "created: personal:todo.md\n", "", 0, ["personal"], id="default"),
        pytest.param(["--vault", "shared"], "created: shared:todo.md\n", "", 0, ["shared"], id="shared"),
        pytest.param(["--vault", "work"], "", "rejected: writing note: no vault named: work\n", 1, [], id="unknown"),
    ],
)
def test_write_names_vault(
    two_vault_env,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    out: str,
    err: str,
    code: int,
    written: list[str],
) -> None:
    # given
    args = ["write", "todo", "--content", "x", "--no-index", *flags]

    # when
    got = cli.main(args)

    # then
    captured = capsys.readouterr()
    assert (got, captured.out, captured.err) == (code, out, err)
    assert [v.name for v in two_vault_env.vaults if (v.path / "todo.md").exists()] == written


@pytest.mark.parametrize(
    "flags, want, code",
    [
        pytest.param([], ["personal:ideas.md § Ideas", "shared:ideas.md § Ideas"], 0, id="all"),
        pytest.param(["--vault", "shared"], ["shared:ideas.md § Ideas"], 0, id="shared"),
        pytest.param(["--vault", "work"], [], 1, id="unknown"),
    ],
)
def test_search_names_vault(
    two_vault_env,
    conn,
    embedder,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    want: list[str],
    code: int,
) -> None:
    # given
    indexer.run(conn, two_vault_env, embedder=embedder)
    capsys.readouterr()

    # when
    got = cli.main(["search", "ideas", "--keyword", *flags])

    # then
    captured = capsys.readouterr()
    assert got == code
    assert sorted(line.split("  ")[1] for line in captured.out.splitlines() if not line.startswith(" ")) == want
    if code:
        assert captured.err == "searching: no vault named: work\n"


def test_status_per_vault(skipped_index, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # given
    config, want = skipped_index
    monkeypatch.setattr(config_mod, "load", lambda: config)

    # when
    codes = [cli.main(["status", "--json"])]
    as_json = json.loads(capsys.readouterr().out)
    codes.append(cli.main(["status"]))
    as_text = capsys.readouterr().out
    codes.append(cli.main(["status", "--skipped"]))
    skipped = capsys.readouterr().out
    codes.append(cli.main(["status", "--skipped", "--json"]))
    skipped_json = json.loads(capsys.readouterr().out)

    # then
    assert codes == [0, 0, 0, 0]
    assert as_json["vaults"] == want
    assert [w for w in as_json["warnings"] if "available offline" in w] == [
        f"indexing shared: 1 file is online-only, so search may miss it or show old text; "
        f"mark {config.vault('shared').path} as available offline"
    ]
    assert "  notes 0, links 0, skipped: 2 conflicted copies, 1 online-only\n" in as_text
    assert f"vault old: {config.vault('old').path} (private, recall off, missing)\n" in as_text
    assert f"vault personal: {config.vault('personal').path} (private, recall on)\n" in as_text
    assert f"vault shared: {config.vault('shared').path} (shared, recall on)\n" in as_text
    assert "warning: indexing shared: 1 file is online-only" in as_text
    assert skipped.splitlines() == [
        "personal:ideas (conflicted copy 2026-12-01).md  conflicted copy",
        "personal:ideas (conflicted copy 2026-12-02).md  conflicted copy",
        "personal:ideas.md  online-only",
        "shared:plans.md  online-only",
    ]
    assert [(r["vault"], r["path"], r["reason"]) for r in skipped_json] == [
        ("personal", "ideas (conflicted copy 2026-12-01).md", "conflicted copy"),
        ("personal", "ideas (conflicted copy 2026-12-02).md", "conflicted copy"),
        ("personal", "ideas.md", "online-only"),
        ("shared", "plans.md", "online-only"),
    ]


@pytest.mark.parametrize("held", [pytest.param(True, id="held"), pytest.param(False, id="free")])
def test_status_watching(
    conn,
    config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    held: bool,
) -> None:
    # given
    monkeypatch.setattr(config_mod, "load", lambda: config)
    lock = FileLock(lock_path(config.db))
    if held:
        lock.acquire()

    # when
    try:
        codes = [cli.main(["status", "--json"])]
        as_json = json.loads(capsys.readouterr().out)
        codes.append(cli.main(["status"]))
        as_text = capsys.readouterr().out
    finally:
        if held:
            lock.release()

    # then
    assert codes == [0, 0]
    assert as_json["watching"] is held
    assert f"watching: {held}\n" in as_text


def test_status_nothing_skipped(
    conn, config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # given
    monkeypatch.setattr(config_mod, "load", lambda: config)

    # when
    code = cli.main(["status", "--skipped"])

    # then
    assert code == 0
    assert capsys.readouterr().out == "no skipped files\n"


def test_cmd_write_busy(
    two_vault_env,
    embedder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    monkeypatch.setattr(indexer, "SAVE_LOCK_TIMEOUT", 0.1)
    monkeypatch.setattr(indexer, "Embedder", lambda: embedder)

    # when
    with index_lock(two_vault_env.db):
        got = cli.main(["write", "todo", "--content", "x"])

    # then
    captured = capsys.readouterr()
    assert got == 0
    assert captured.out == "created: personal:todo.md\n"
    assert "saved; the index will catch up" in captured.err
    assert (two_vault_env.vault("personal").path / "todo.md").is_file()


@pytest.mark.parametrize("busy", [pytest.param(True, id="busy"), pytest.param(False, id="free")])
def test_cmd_index(
    two_vault_env,
    embedder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    busy: bool,
) -> None:
    # given
    monkeypatch.setattr(cli, "WAIT_NOTICE_SECONDS", 0.1)
    monkeypatch.setattr(indexer, "Embedder", lambda: embedder)
    held = threading.Event()
    release = threading.Event()

    def hold() -> None:
        with index_lock(two_vault_env.db):
            held.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    if busy:
        holder.start()
        held.wait(10)
        threading.Timer(0.5, release.set).start()

    # when
    got = cli.main(["index"])

    # then
    if busy:
        holder.join()
    captured = capsys.readouterr()
    assert got == 0
    assert ("waiting for another index run" in captured.err) == busy
    assert captured.out.startswith("indexed: +")


@pytest.fixture
def config_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    yaml_path, toml_path = tmp_path / "config.yaml", tmp_path / "config.toml"
    monkeypatch.setattr(config_mod, "CONFIG_PATH", yaml_path)
    monkeypatch.setattr(config_mod, "LEGACY_CONFIG_PATH", toml_path)
    return yaml_path, toml_path


@pytest.mark.parametrize(
    "toml, flags, expected_code",
    [
        pytest.param('[[vaults]]\nname = "personal"\npath = "{tmp}/notes"\n', [], 0, id="yaml"),
        pytest.param('[[vaults]]\nname = "personal"\npath = "{tmp}/notes"\n', ["--json"], 0, id="json"),
        pytest.param('[[vaults]]\nname = "My Notes"\npath = "notes"\n', [], 2, id="broken-file"),
    ],
)
def test_config_show(
    tmp_path: Path,
    config_paths: tuple[Path, Path],
    capsys: pytest.CaptureFixture[str],
    toml: str,
    flags: list[str],
    expected_code: int,
) -> None:
    # given
    _, toml_path = config_paths
    toml_path.write_text(toml.format(tmp=tmp_path.as_posix()), encoding="utf-8")

    # when
    code = cli.main(["config", "show", *flags])

    # then
    out, err = capsys.readouterr()
    assert code == expected_code
    if expected_code:
        assert err.startswith(f"reading config: {toml_path}: vault name 'My Notes'")
        return
    parse = json.loads if flags else yaml.safe_load
    assert parse(out) == config_file.to_data(config_mod.load())


@pytest.mark.parametrize(
    "existing, stdin, expected_code, expected_out, expected_err",
    [
        pytest.param(
            None,
            '{"vaults": [{"name": "personal", "path": "{tmp}/notes"}]}',
            0,
            {"saved": "{tmp}/config.yaml", "reindex": True},
            "",
            id="valid",
        ),
        pytest.param(None, "[1, 2]", 2, None, "saving config: expected a JSON object on stdin\n", id="not-an-object"),
        pytest.param(None, "{oops", 2, None, "saving config: expected a JSON object on stdin\n", id="not-json"),
        pytest.param(
            "vaults: [unclosed\n",
            '{"search": {"default_limit": 3}}',
            0,
            {"saved": "{tmp}/config.yaml", "reindex": True},
            "",
            id="replaces-broken-file",
        ),
        pytest.param(
            "search:\n  default_limit: 5\n",
            '{"search": {"default_limit": 3}}',
            0,
            {"saved": "{tmp}/config.yaml", "reindex": False},
            "",
            id="no-reindex",
        ),
    ],
)
def test_config_set(
    tmp_path: Path,
    config_paths: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    existing: str | None,
    stdin: str,
    expected_code: int,
    expected_out: dict | None,
    expected_err: str,
) -> None:
    # given
    yaml_path, _ = config_paths
    if existing is not None:
        yaml_path.write_text(existing, encoding="utf-8")
    tmp = tmp_path.as_posix()
    piped = stdin.replace("{tmp}", tmp).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(piped), encoding="utf-8"))

    # when
    code = cli.main(["config", "set"])

    # then
    out, err = capsys.readouterr()
    assert code == expected_code
    assert err == expected_err
    if expected_out is None:
        assert out == ""
        return
    assert json.loads(out) == {**expected_out, "saved": str(Path(expected_out["saved"].replace("{tmp}", tmp)))}
    assert config_mod.load(yaml_path).vaults == config_mod._config(json.loads(piped)).vaults
