from __future__ import annotations

from itertools import accumulate

from .chunker import sections


def split_parts(text: str, max_chars: int = 40_000) -> list[str]:
    offsets = list(accumulate((len(line) for line in text.splitlines(keepends=True)), initial=0))
    headings = [offsets[start - 1] for title, _, start, _, _ in sections(text) if title]
    parts = []
    done = 0
    while len(text) - done > max_chars:
        cut = _cut(text, headings, done + max_chars // 2, done + max_chars)
        parts.append(text[done:cut])
        done = cut
    parts.append(text[done:])
    return parts


def section_list(text: str, cap: int = 100) -> str:
    titles = [title for title, *_ in sections(text) if title]
    lines = [f"- {title}" for title in titles[:cap]]
    if len(titles) > cap:
        lines.append(f"and {len(titles) - cap} more")
    return "\n".join(lines)


def leading_line(text: str, max_chars: int = 200) -> str:
    found = sections(text)
    if not found or found[0][0]:
        return ""
    return found[0][4].strip().split("\n", 1)[0][:max_chars]


def _cut(text: str, headings: list[int], low: int, high: int) -> int:
    inside = [h for h in headings if low <= h <= high]
    if inside:
        return inside[-1]
    blank = text.rfind("\n\n", low, high)
    if blank != -1:
        return blank + 2
    return high
