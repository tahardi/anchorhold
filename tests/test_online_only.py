from __future__ import annotations

from types import SimpleNamespace

import pytest

from anchorhold.online_only import is_online_only


@pytest.mark.parametrize(
    "stat, want",
    [
        pytest.param(SimpleNamespace(st_file_attributes=0x1000), True, id="offline"),
        pytest.param(SimpleNamespace(st_file_attributes=0x40000), True, id="recall-on-open"),
        pytest.param(SimpleNamespace(st_file_attributes=0x400000), True, id="recall-on-data-access"),
        pytest.param(SimpleNamespace(st_file_attributes=0x20), False, id="normal-file"),
        pytest.param(SimpleNamespace(), False, id="no-attributes"),
    ],
)
def test_is_online_only(stat: SimpleNamespace, want: bool) -> None:
    # when
    got = is_online_only(stat)

    # then
    assert got is want
