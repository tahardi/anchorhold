"""Vault filesystem scan and note metadata extraction."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .markdown_text import outside_fences
from .online_only import is_online_only
from .skipped_file import SkippedFile, SkipReason
from .vault_config import VaultConfig

_JUNCTION_TAG = 0xA0000003
INDEXED_SUFFIXES = {".md", ".qmd", ".rmd"}
_INLINE_TAG = re.compile(r"(?:^|\s)#([A-Za-z0-9_][\w/-]*)")
_H1 = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


@dataclass
class NoteFile:
    path: str  # vault-relative posix path
    abs_path: Path
    mtime: float
    size: int
    vault: str


@dataclass
class ParsedNote:
    title: str
    tags: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    text: str = ""
    content_hash: str = ""


@dataclass
class ScanResult:
    notes: list[NoteFile] = field(default_factory=list)
    skipped: list[SkippedFile] = field(default_factory=list)
    links: int = 0
    unreadable: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.unreadable


def scan(vault: VaultConfig, exclude: list[str]) -> ScanResult:
    excluded = set(exclude)
    result = ScanResult()

    def walk(folder: str) -> None:
        try:
            with os.scandir(folder) as listing:
                entries = sorted(listing, key=lambda e: e.name)
        except OSError:
            result.unreadable.append(_relative(vault, folder) if folder != str(vault.path) else str(vault.path))
            return
        for entry in entries:
            if entry.name in excluded or entry.name.startswith((".", "~$")):
                continue
            if _is_link(entry):
                result.links += 1
            elif entry.is_dir(follow_symlinks=False):
                walk(entry.path)
            elif _is_indexed(entry.name) and entry.is_file(follow_symlinks=False):
                _add(vault, entry, result)

    walk(str(vault.path))
    return result


def _add(vault: VaultConfig, entry: os.DirEntry, result: ScanResult) -> None:
    path = _relative(vault, entry.path)
    try:
        st = _stat(entry)
    except OSError:
        result.unreadable.append(path)
        return
    reason = None
    if "conflicted copy" in entry.name.lower():
        reason = SkipReason.CONFLICTED
    elif is_online_only(st):
        reason = SkipReason.ONLINE_ONLY
    if reason:
        result.skipped.append(SkippedFile(vault.name, path, reason, st.st_size, st.st_mtime))
    else:
        result.notes.append(NoteFile(path, Path(entry.path), st.st_mtime, st.st_size, vault.name))


def _is_indexed(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in INDEXED_SUFFIXES


def _stat(entry: os.DirEntry) -> os.stat_result:
    return entry.stat(follow_symlinks=False)


def _relative(vault: VaultConfig, path: str) -> str:
    return Path(path).relative_to(vault.path).as_posix()


def _is_link(entry: os.DirEntry) -> bool:
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)
    if is_junction is not None:
        return is_junction()
    return getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) == _JUNCTION_TAG


def parse(note: NoteFile) -> ParsedNote:
    raw = note.abs_path.read_bytes()
    content_hash = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig", errors="replace")

    fm = _frontmatter(text)
    tags = _as_str_list(fm.get("tags")) + _as_str_list(fm.get("tag"))
    prose = outside_fences(text)
    tags += _INLINE_TAG.findall(prose)
    aliases = _as_str_list(fm.get("aliases")) + _as_str_list(fm.get("alias"))

    title = fm.get("title")
    if not isinstance(title, str) or not title.strip():
        m = _H1.search(prose)
        title = m.group(1) if m else Path(note.path).stem

    return ParsedNote(
        title=title.strip(),
        tags=sorted({t.lower().lstrip("#") for t in tags if t}),
        aliases=[a for a in aliases if a],
        text=text,
        content_hash=content_hash,
    )


def _frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = re.search(r"^(?:---|\.\.\.)\s*$", text[3:], re.MULTILINE)
    if not end:
        return {}
    try:
        data = yaml.safe_load(text[3 : 3 + end.start()])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [t.strip() for t in value.split(",") if t.strip()]
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return []
