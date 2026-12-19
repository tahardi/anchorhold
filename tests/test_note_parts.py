from __future__ import annotations

import pytest

from anchorhold.note_parts import section_list, split_parts

WITH_HEADINGS = "intro\n\n" + "".join(f"# Part {i}\n\n" + "word " * 2000 + "\n\n" for i in range(8))
BLANK_LINES = "".join("line " * 2000 + "\n\n" for _ in range(10))
FENCED = "intro\n\n" + "line " * 5000 + "\n\n```bash\n" + "# comment\necho hi\n" * 1000 + "```\n" + "tail " * 2000
NO_BREAKS = "x" * 100_000


@pytest.mark.parametrize(
    "text, count, later_start",
    [
        ("# Short\n\nbody\n", 1, ""),
        (WITH_HEADINGS, 3, "# Part "),
        (BLANK_LINES, 4, "line "),
        (FENCED, 2, "```bash"),
        (NO_BREAKS, 3, "x"),
        ("x" * 40_000, 1, "x"),
        ("x" * 40_001, 2, "x"),
    ],
    ids=["short", "headings", "blank-lines", "fenced", "no-breaks", "at-limit", "over-limit"],
)
def test_split_parts(text: str, count: int, later_start: str):
    # when
    got = split_parts(text)

    # then
    assert "".join(got) == text
    assert len(got) == count
    assert all(len(part) <= 40_000 for part in got)
    assert all(part.startswith(later_start) for part in got[1:])


@pytest.mark.parametrize(
    "headings, want_last",
    [
        (0, ""),
        (100, "- Heading 99"),
        (101, "and 1 more"),
    ],
)
def test_section_list(headings: int, want_last: str):
    # given
    text = "".join(f"# Heading {i}\n\nbody\n\n" for i in range(headings))

    # when
    got = section_list(text)

    # then
    assert got.split("\n")[-1] == want_last
    assert "- Heading 100" not in got
