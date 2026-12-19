"""Split markdown into heading-scoped chunks.

Line scanner: strips YAML frontmatter, ignores headings inside fenced code
blocks, splits on ATX headings while tracking a heading stack so each chunk
carries its full heading path ("Setup > Docker > Volumes"). Sections larger
than MAX_CHUNK_CHARS are split at the last blank line, line break, sentence
end, or space that fits, with a small overlap.

Known limitations (by design): setext headings and Obsidian %% comments are
not special-cased; they merge into the enclosing chunk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHUNK_CHARS = 700
OVERLAP_CHARS = 100

_ATX = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^(\s{0,3})(`{3,}|~{3,})")
_SPACE = re.compile(r"\s")
_SENTENCE_ENDS = (". ", "? ", "! ")


@dataclass
class Chunk:
    seq: int
    heading_path: str
    level: int
    start_line: int  # 1-based, inclusive
    end_line: int
    text: str


def strip_frontmatter(lines: list[str]) -> int:
    """Return the index of the first content line after YAML frontmatter."""
    if not lines or lines[0].rstrip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return i + 1
    return 0  # unterminated frontmatter: treat as content


def sections(text: str) -> list[tuple[str, int, int, int, str]]:
    lines = text.splitlines()
    start = strip_frontmatter(lines)

    sections: list[tuple[str, int, int, int, str]] = []  # heading_path, level, start_line, end_line, body
    stack: list[tuple[int, str]] = []  # (level, title)
    cur_lines: list[str] = []
    cur_start = start + 1
    cur_path = ""
    cur_level = 0
    fence: str | None = None  # active fence marker, e.g. "```"

    def flush(end_line: int) -> None:
        body = "\n".join(cur_lines).strip("\n")
        if body.strip() or cur_path:
            sections.append((cur_path, cur_level, cur_start, end_line, body))

    for i in range(start, len(lines)):
        line = lines[i]
        m_fence = _FENCE.match(line)
        if m_fence:
            marker = m_fence.group(2)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            cur_lines.append(line)
            continue
        m = _ATX.match(line) if fence is None else None
        if not m:
            cur_lines.append(line)
            continue

        flush(i)
        level = len(m.group(1))
        title = m.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        cur_path = " > ".join(t for _, t in stack)
        cur_level = level
        cur_start = i + 1
        cur_lines = []

    flush(len(lines))
    return sections


def chunk(text: str) -> list[Chunk]:
    lines = text.splitlines()
    chunks: list[Chunk] = []
    for heading_path, level, start_line, end_line, body in sections(text):
        for part in _split_large(body):
            chunks.append(
                Chunk(
                    seq=len(chunks),
                    heading_path=heading_path,
                    level=level,
                    start_line=start_line,
                    end_line=end_line,
                    text=part,
                )
            )
    if not chunks:
        chunks.append(Chunk(seq=0, heading_path="", level=0, start_line=1, end_line=len(lines), text=""))
    return chunks


def _split_large(body: str) -> list[str]:
    parts: list[str] = []
    start = 0
    while len(body) - start > MAX_CHUNK_CHARS:
        cut = _cut(body, start + OVERLAP_CHARS + 1, start + MAX_CHUNK_CHARS)
        parts.append(body[start:cut])
        space = _SPACE.search(body, cut - OVERLAP_CHARS, cut)
        start = space.end() if space else cut - OVERLAP_CHARS
    parts.append(body[start:])
    return [p.strip() for p in parts if p.strip()]


def _cut(body: str, lo: int, hi: int) -> int:
    for seps, after in ((("\n\n",), 0), (("\n",), 0), (_SENTENCE_ENDS, 1), ((" ",), 0)):
        found = max(body.rfind(sep, lo, hi) for sep in seps)
        if found >= 0:
            return found + after
    return hi
