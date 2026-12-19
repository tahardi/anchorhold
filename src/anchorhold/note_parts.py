from __future__ import annotations

import re

from .chunker import sections

_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)


def split_parts(text: str, max_chars: int = 40_000) -> list[str]:
    parts = []
    while len(text) > max_chars:
        cut = _cut(text, max_chars)
        parts.append(text[:cut])
        text = text[cut:]
    parts.append(text)
    return parts


def section_list(text: str, cap: int = 100) -> str:
    titles = [title for title, *_ in sections(text) if title]
    lines = [f"- {title}" for title in titles[:cap]]
    if len(titles) > cap:
        lines.append(f"and {len(titles) - cap} more")
    return "\n".join(lines)


def _cut(text: str, max_chars: int) -> int:
    floor = max_chars // 2
    headings = [m.start() for m in _HEADING.finditer(text, floor, max_chars + 1)]
    if headings:
        return headings[-1]
    blank = text.rfind("\n\n", floor, max_chars)
    if blank != -1:
        return blank + 2
    return max_chars
