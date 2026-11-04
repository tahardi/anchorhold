from __future__ import annotations

from pathlib import Path

from .chunker import sections


def read_note(vault: Path, path: str, heading: str | None = None) -> str | None:
    text = (vault / path).read_text(encoding="utf-8")
    if not heading:
        return text

    needle = heading.lower()
    lines = text.splitlines()
    spans = [(start, end) for title, _, start, end, _ in sections(text) if needle in title.lower()]
    if not spans:
        return None

    return "\n".join("\n".join(lines[start - 1 : end]) for start, end in spans)
