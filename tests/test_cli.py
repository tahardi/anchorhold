from __future__ import annotations

import io
from pathlib import Path

import pytest

from anchorhold import cli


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
