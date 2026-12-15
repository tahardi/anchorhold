from __future__ import annotations

import io
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from anchorhold import cli, indexer
from anchorhold.indexer import IndexStats


@pytest.mark.parametrize(
    "raw, expect_truncated",
    [
        pytest.param(b"x" * 100, False, id="under-limit-untouched"),
        pytest.param(b"x" * 3_000, True, id="over-limit-truncated"),
        pytest.param(b"\xff\xfe" + b"x" * 3_000, True, id="not-utf8-truncated"),
        pytest.param(("—" * 2_000).encode("utf-8"), True, id="multibyte-truncated"),
    ],
)
def test_truncate_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: bytes,
    expect_truncated: bool,
) -> None:
    # given
    monkeypatch.setattr(cli, "MAX_LOG_BYTES", 1_000)
    log = tmp_path / "cron.log"
    log.write_bytes(raw)

    # when
    cli._truncate_log(log)

    # then
    assert (len(log.read_bytes()) < len(raw)) is expect_truncated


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
def index_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(cli, "MAX_LOG_BYTES", 1_000)
    monkeypatch.setenv("ANCHORHOLD_VAULT", str(tmp_path))
    monkeypatch.setenv("ANCHORHOLD_DB", str(tmp_path / "index.db"))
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
