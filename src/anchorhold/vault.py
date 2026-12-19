"""Vault filesystem scan and note metadata extraction."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .vault_config import VaultConfig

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


def scan(vault: VaultConfig, exclude: list[str]) -> list[NoteFile]:
    """Walk the vault for .md files, pruning excluded directory names."""
    excluded = set(exclude)
    notes: list[NoteFile] = []

    def walk(d: Path) -> None:
        for entry in sorted(d.iterdir()):
            if entry.name in excluded or entry.name.startswith("."):
                continue
            if entry.is_dir():
                walk(entry)
            elif entry.is_file() and entry.suffix.lower() == ".md":
                st = entry.stat()
                notes.append(
                    NoteFile(
                        path=entry.relative_to(vault.path).as_posix(),
                        abs_path=entry,
                        mtime=st.st_mtime,
                        size=st.st_size,
                        vault=vault.name,
                    )
                )

    walk(vault.path)
    return notes


def parse(note: NoteFile) -> ParsedNote:
    raw = note.abs_path.read_bytes()
    content_hash = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig", errors="replace")

    fm = _frontmatter(text)
    tags = _as_str_list(fm.get("tags")) + _as_str_list(fm.get("tag"))
    tags += _INLINE_TAG.findall(text)
    aliases = _as_str_list(fm.get("aliases")) + _as_str_list(fm.get("alias"))

    title = fm.get("title")
    if not isinstance(title, str) or not title.strip():
        m = _H1.search(text)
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
