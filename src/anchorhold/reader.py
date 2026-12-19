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

    matched = match_sections(text, heading)
    if matched is None:
        return None
    lines = text.splitlines()
    return "\n".join("\n".join(lines[start - 1 : end]) for _, _, start, end, _ in matched)


def match_sections(text: str, heading: str) -> list[tuple[str, int, int, int, str]] | None:
    needle = heading.lower()
    found = sections(text)
    paths = [title.lower() for title, *_ in found if title]
    exact = [path for path in paths if needle in (path, path.rsplit(" > ", 1)[-1])]
    matched = [s for s in found if s[0] and _matches(s[0].lower(), needle, exact)]
    if not matched:
        return None
    return [s for s in found if not s[0]] + matched


def _matches(path: str, needle: str, exact: list[str]) -> bool:
    if exact:
        return any(path == e or path.startswith(f"{e} > ") for e in exact)
    return needle in path
