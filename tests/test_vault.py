from __future__ import annotations

import os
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


def test_scan_skips(tmp_path: Path, link_folder) -> None:
    # given
    root, outside = tmp_path / "vault", tmp_path / "outside"
    (root / "drafts").mkdir(parents=True)
    outside.mkdir()
    (outside / "elsewhere.md").write_text("# Elsewhere\n", encoding="utf-8", newline="")
    (root / "plan.md").write_text("# Plan\n", encoding="utf-8", newline="")
    (root / "plan (conflicted copy 2026-12-01).md").write_text("# Plan\n", encoding="utf-8", newline="")
    (root / "drafts" / "Plan (Conflicted Copy 2026-12-02).md").write_text("# Plan\n", encoding="utf-8", newline="")
    (root / "~$plan.docx").write_bytes(b"lock")
    (root / "~$plan.md").write_text("# Lock\n", encoding="utf-8", newline="")
    try:
        (root / "linked.md").symlink_to(outside / "elsewhere.md")
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    link_folder(root / "linked", outside)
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
        ("personal", "drafts/Plan (Conflicted Copy 2026-12-02).md", SkipReason.CONFLICTED),
        ("personal", "plan (conflicted copy 2026-12-01).md", SkipReason.CONFLICTED),
    ]
    assert result.links == 2
    assert result.unreadable == ([] if sys.platform == "win32" else ["locked"])
    assert result.complete is (sys.platform == "win32")


def test_scan_file_gone_before_stat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # given
    root = tmp_path / "vault"
    root.mkdir()
    (root / "plan.md").write_text("# Plan\n", encoding="utf-8", newline="")
    (root / "gone.md").write_text("# Gone\n", encoding="utf-8", newline="")
    stat = vault._stat

    def vanish(entry: os.DirEntry) -> os.stat_result:
        if entry.name == "gone.md":
            raise FileNotFoundError(entry.path)
        return stat(entry)

    monkeypatch.setattr(vault, "_stat", vanish)

    # when
    result = vault.scan(VaultConfig("personal", root), [])

    # then
    assert [n.path for n in result.notes] == ["plan.md"]
    assert result.unreadable == ["gone.md"]


@pytest.mark.parametrize(
    "name, lines, title, tags",
    [
        pytest.param(
            "analysis.Rmd",
            [
                "```{r setup}",
                "# Load data",
                'palette <- c("#FF0000")',
                "```",
                "",
                "# Survival Analysis",
                "",
                "#stats",
            ],
            "Survival Analysis",
            ["stats"],
            id="rmd-code-ignored",
        ),
        pytest.param(
            "plan.md",
            ["~~~", "# Not a title", "#hidden", "~~~", "", "body"],
            "plan",
            [],
            id="md-only-heading-in-fence-falls-back-to-stem",
        ),
        pytest.param(
            "plan.qmd",
            ["---", "title: Front Title", "---", "```", "# Code Title", "```", "# Heading"],
            "Front Title",
            [],
            id="frontmatter-title-wins",
        ),
        pytest.param(
            "plan.md",
            ["#both", "```", "#both", "#only-code", "```"],
            "plan",
            ["both"],
            id="tag-in-and-out-of-fence",
        ),
        pytest.param(
            "plan.md",
            ["    ```", "# Indented", "    ```"],
            "Indented",
            [],
            id="indented-marker-is-not-a-fence",
        ),
    ],
)
def test_parse_ignores_code(
    tmp_path: Path,
    name: str,
    lines: list[str],
    title: str,
    tags: list[str],
) -> None:
    # given
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    note = vault.NoteFile(
        path=name,
        abs_path=path,
        mtime=0.0,
        size=path.stat().st_size,
        vault="personal",
    )

    # when
    parsed = vault.parse(note)

    # then
    assert (parsed.title, parsed.tags) == (title, tags)
    assert parsed.text == "\n".join(lines) + "\n"


def test_scan_file_types(tmp_path: Path) -> None:
    # given
    names = ["a.md", "b.qmd", "c.Rmd", "d.RMD", "e.txt", "f.rmd.bak", "Rmd", "sub/g.qmd"]
    (tmp_path / "sub").mkdir()
    for name in names:
        (tmp_path / name).write_text("# Note\n", encoding="utf-8", newline="")

    # when
    result = vault.scan(VaultConfig("personal", tmp_path), [])

    # then
    assert [n.path for n in result.notes] == [
        "a.md",
        "b.qmd",
        "c.Rmd",
        "d.RMD",
        "sub/g.qmd",
    ]
