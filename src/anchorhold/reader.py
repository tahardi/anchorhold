from __future__ import annotations

from pathlib import Path
from sqlite3 import Connection, Row

from . import db
from .chunker import sections
from .config import Config


class ReadError(LookupError):
    pass


def locate(conn: Connection, config: Config, path: str, vault: str | None = None) -> tuple[Row, Path]:
    if vault and config.vault(vault) is None:
        raise ReadError(f"reading note: no vault named: {vault}")
    rows = db.find_notes(conn, path, vault)
    if not rows:
        raise ReadError(f"reading note: note not found: {path}")
    if len(rows) > 1:
        matches = "\n".join(f"{r['vault']}: {r['path']}" for r in rows)
        raise ReadError(f"reading note: several notes match, pass vault:\n{matches}")
    row = rows[0]
    note_vault = config.vault(row["vault"])
    if note_vault is None:
        raise ReadError(f"reading note: no vault named: {row['vault']}")
    return row, note_vault.path / row["path"]


def read_note(file: Path, heading: str | None = None) -> str | None:
    text = file.read_text(encoding="utf-8")
    if not heading:
        return text

    needle = heading.lower()
    lines = text.splitlines()
    found = sections(text)
    titled = [(title.lower(), start, end) for title, _, start, end, _ in found if title]
    exact = [path for path, _, _ in titled if needle in (path, path.rsplit(" > ", 1)[-1])]
    if exact:
        matched = [(start, end) for path, start, end in titled if any(_within(path, e) for e in exact)]
    else:
        matched = [(start, end) for path, start, end in titled if needle in path]
    if not matched:
        return None

    leading = [(start, end) for title, _, start, end, _ in found if not title]
    spans = leading + matched
    return "\n".join("\n".join(lines[start - 1 : end]) for start, end in spans)


def _within(path: str, section: str) -> bool:
    return path == section or path.startswith(f"{section} > ")
