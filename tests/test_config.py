from __future__ import annotations

from pathlib import Path

import pytest

from anchorhold import config as config_mod


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b"[search]\ndefault_limit = 3\n", id="no-bom"),
        pytest.param(b"\xef\xbb\xbf[search]\ndefault_limit = 3\n", id="utf8-bom"),
    ],
)
def test_load_reads_config_with_or_without_bom(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: bytes,
) -> None:
    # given
    monkeypatch.delenv("ANCHORHOLD_VAULT", raising=False)
    monkeypatch.delenv("ANCHORHOLD_DB", raising=False)
    path = tmp_path / "config.toml"
    path.write_bytes(raw)

    # when
    cfg = config_mod.load(path)

    # then
    assert cfg.default_limit == 3
