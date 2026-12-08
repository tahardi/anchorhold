from __future__ import annotations

from pathlib import Path

from .chunker import sections


def read_note(vault: Path, path: str, heading: str | None = None) -> str | None:
    text = (vault / path).read_text(encoding="utf-8")
    if not heading:
        return text

    needle = heading.lower()
    lines = text.splitlines()
    found = sections(text)
    matched = [(start, end) for title, _, start, end, _ in found if title and needle in title.lower()]
    if not matched:
        return None

    leading = [(start, end) for title, _, start, end, _ in found if not title]
    spans = leading + matched
    return "\n".join("\n".join(lines[start - 1 : end]) for start, end in spans)
