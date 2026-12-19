from __future__ import annotations

from pathlib import Path

import pytest

from anchorhold.reader import read_note

NESTED = """---
tags: [x]
---
intro line

# Setup

setup body

## Docker

docker body

## Volumes ##

volumes body

# Other

other body
"""


@pytest.mark.parametrize(
    "heading, want",
    [
        (None, NESTED),
        (
            "setup",
            "intro line\n\n# Setup\n\nsetup body\n\n## Docker\n\ndocker body\n\n## Volumes ##\n\nvolumes body\n",
        ),
        ("volumes", "intro line\n\n## Volumes ##\n\nvolumes body\n"),
        ("Other", "intro line\n\n# Other\n\nother body"),
        ("missing", None),
    ],
)
def test_read_note(tmp_path: Path, heading: str | None, want: str | None):
    # given
    (tmp_path / "n.md").write_text(NESTED, encoding="utf-8")

    # when
    got = read_note(tmp_path / "n.md", heading)

    # then
    assert got == want


def test_read_note_large_section_has_no_overlap(vault: Path):
    # given
    raw = (vault / "huge-note.md").read_text(encoding="utf-8")
    section = raw[raw.index("## One Giant Section") :].rstrip("\n")

    # when
    whole = read_note(vault / "huge-note.md")
    part = read_note(vault / "huge-note.md", "giant")

    # then
    assert whole == raw
    assert part.rstrip("\n") == section


@pytest.mark.parametrize(
    "leading, want",
    [
        (True, "{marker}\n\n# Release Steps\n\nship it"),
        (False, "# Release Steps\n\nship it"),
    ],
    ids=["marker", "no-leading-text"],
)
def test_read_note_keeps_the_leading_section(tmp_path: Path, vm_marker: str, leading: bool, want: str):
    # given
    body = (f"{vm_marker}\n\n" if leading else "") + "# Release Steps\n\nship it\n"
    want = want.format(marker=vm_marker)
    (tmp_path / "n.md").write_text(f"---\nsource: xena-vm\n---\n{body}", encoding="utf-8")

    # when
    got = read_note(tmp_path / "n.md", "Release Steps")
    missing = read_note(tmp_path / "n.md", "nope")

    # then
    assert got == want
    assert missing is None
