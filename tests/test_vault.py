from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from anchorhold import vault
from anchorhold.skipped_file import SkipReason
from anchorhold.vault_config import VaultConfig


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


def _link_folder(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def test_scan_skips(tmp_path: Path) -> None:
    # given
    root, outside = tmp_path / "vault", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "elsewhere.md").write_text("# Elsewhere\n", encoding="utf-8", newline="")
    (root / "plan.md").write_text("# Plan\n", encoding="utf-8", newline="")
    (root / "plan (conflicted copy 2026-12-01).md").write_text("# Plan\n", encoding="utf-8", newline="")
    (root / "~$plan.docx").write_bytes(b"lock")
    (root / "~$plan.md").write_text("# Lock\n", encoding="utf-8", newline="")
    (root / "linked.md").symlink_to(outside / "elsewhere.md")
    _link_folder(root / "linked", outside)
    locked = root / "locked"
    if sys.platform != "win32":
        locked.mkdir()
        (locked / "hidden-away.md").write_text("# Hidden\n", encoding="utf-8", newline="")
        locked.chmod(0)

    # when
    try:
        result = vault.scan(VaultConfig("personal", root), [])
    finally:
        if locked.exists():
            locked.chmod(0o755)

    # then
    assert [n.path for n in result.notes] == ["plan.md"]
    assert [(s.vault, s.path, s.reason) for s in result.skipped] == [
        ("personal", "plan (conflicted copy 2026-12-01).md", SkipReason.CONFLICTED),
    ]
    assert result.links == 2
    assert result.complete is (sys.platform == "win32")
