from __future__ import annotations

import pytest

from anchorhold.debounce import Debounce

EVERY_SECOND = [float(t) for t in range(10, 41)]


@pytest.mark.parametrize(
    "steps, now, want",
    [
        pytest.param([], 100.0, False, id="nothing-pending"),
        pytest.param([10.0], 11.9, False, id="one-change-settling"),
        pytest.param([10.0], 12.0, True, id="one-change-quiet"),
        pytest.param(EVERY_SECOND[:-1], 39.5, False, id="every-second-before-longest"),
        pytest.param(EVERY_SECOND, 40.0, True, id="every-second-at-longest"),
        pytest.param([10.0, None], 50.0, False, id="cleared"),
        pytest.param([10.0, None, 50.0], 51.0, False, id="cleared-then-settling"),
        pytest.param([10.0, None, 50.0], 52.0, True, id="cleared-then-quiet"),
    ],
)
def test_Debounce_due(steps: list[float | None], now: float, want: bool) -> None:
    # given
    debounce = Debounce()
    for step in steps:
        if step is None:
            debounce.clear()
        else:
            debounce.touch(step)

    # when
    got = debounce.due(now)

    # then
    assert got is want
