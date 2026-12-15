from __future__ import annotations

import io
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


@pytest.mark.parametrize(
    "existing, stats, extra_args, expected_in_log, expect_trimmed",
    [
        pytest.param(
            b"old line\n",
            IndexStats(added=1),
            [],
            "indexed: +1",
            False,
            id="appends-after-existing-lines",
        ),
        pytest.param(
            None,
            IndexStats(added=2),
            [],
            "indexed: +2",
            False,
            id="creates-missing-log",
        ),
        pytest.param(
            b"x" * 3_000,
            IndexStats(added=1),
            [],
            "indexed: +1",
            True,
            id="trims-oversized-log-first",
        ),
        pytest.param(
            b"old line\n",
            IndexStats(warnings=["model unavailable"]),
            ["--quiet"],
            "warning: model unavailable",
            False,
            id="warnings-go-to-log",
        ),
        pytest.param(
            b"old line\n",
            IndexStats(),
            ["--quiet"],
            "",
            False,
            id="quiet-no-work-adds-nothing",
        ),
    ],
)
def test_index_log_option(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    existing: bytes | None,
    stats: IndexStats,
    extra_args: list[str],
    expected_in_log: str,
    expect_trimmed: bool,
) -> None:
    # given
    monkeypatch.setattr(cli, "MAX_LOG_BYTES", 1_000)
    monkeypatch.setenv("ANCHORHOLD_VAULT", str(tmp_path))
    monkeypatch.setenv("ANCHORHOLD_DB", str(tmp_path / "index.db"))
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: stats)
    log = tmp_path / "cron.log"
    if existing is not None:
        log.write_bytes(existing)

    # when
    code = cli.main(["index", *extra_args, "--log", str(log)])

    # then
    written = log.read_bytes().decode("utf-8")
    captured = capsys.readouterr()
    assert code == 0
    assert expected_in_log in written
    assert captured.out == ""
    assert captured.err == ""
    if existing == b"old line\n":
        assert written.startswith("old line\n")
    if expect_trimmed:
        assert len(written) < 1_000


def test_index_without_log_prints_to_stdout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    monkeypatch.setenv("ANCHORHOLD_VAULT", str(tmp_path))
    monkeypatch.setenv("ANCHORHOLD_DB", str(tmp_path / "index.db"))
    monkeypatch.setattr(indexer, "run", lambda *args, **kwargs: IndexStats(added=1))
    monkeypatch.setattr(cli, "LOG_PATH", tmp_path / "default.log")

    # when
    code = cli.main(["index"])

    # then
    assert code == 0
    assert "indexed: +1" in capsys.readouterr().out
