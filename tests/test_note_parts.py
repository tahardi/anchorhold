from __future__ import annotations

import pytest

from anchorhold.note_parts import split_parts

WITH_HEADINGS = "intro\n\n" + "".join(f"# Part {i}\n\n" + "word " * 2000 + "\n\n" for i in range(8))
BLANK_LINES = "".join("line " * 2000 + "\n\n" for _ in range(10))
NO_BREAKS = "x" * 100_000


@pytest.mark.parametrize(
    "text, count, later_start",
    [
        ("# Short\n\nbody\n", 1, ""),
        (WITH_HEADINGS, 3, "# Part "),
        (BLANK_LINES, 4, "line "),
        (NO_BREAKS, 3, "x"),
    ],
    ids=["short", "headings", "blank-lines", "no-breaks"],
)
def test_split_parts(text: str, count: int, later_start: str):
    # when
    got = split_parts(text)

    # then
    assert "".join(got) == text
    assert len(got) == count
    assert all(len(part) <= 40_000 for part in got)
    assert all(part.startswith(later_start) for part in got[1:])
