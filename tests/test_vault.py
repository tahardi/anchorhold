from __future__ import annotations

from pathlib import Path

import pytest

from anchorhold import vault


@pytest.mark.parametrize(
    "prefix",
    [
        pytest.param(b"", id="no-bom"),
        pytest.param(b"\xef\xbb\xbf", id="utf8-bom"),
    ],
)
def test_parse_reads_frontmatter_with_or_without_bom(tmp_path: Path, prefix: bytes) -> None:
    # given
    path = tmp_path / "note.md"
    path.write_bytes(prefix + b"---\ntitle: Real Title\ntags: [alpha]\n---\nbody\n")
    note = vault.NoteFile(path="note.md", abs_path=path, mtime=0.0, size=path.stat().st_size, vault="personal")

    # when
    parsed = vault.parse(note)

    # then
    assert (parsed.title, parsed.tags) == ("Real Title", ["alpha"])
