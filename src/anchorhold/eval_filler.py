from __future__ import annotations

import random
import re
from pathlib import Path

from .chunker import MAX_CHUNK_CHARS

SECTIONS_PER_NOTE = 10
WORDS_PER_SECTION = 50
LONGEST_WORD = (MAX_CHUNK_CHARS // WORDS_PER_SECTION) - 1
WORD = re.compile(rf"\b[a-z]{{3,{LONGEST_WORD}}}\b")


def write_filler(root: Path, sections: int, source: Path, seed: int = 0) -> None:
    words = sorted({w for p in sorted(source.rglob("*.md")) for w in WORD.findall(p.read_text(encoding="utf-8"))})
    rng = random.Random(seed)
    root.mkdir(parents=True, exist_ok=True)
    for note, first in enumerate(range(0, sections, SECTIONS_PER_NOTE)):
        parts = [
            f"## Part {k}\n\n{' '.join(rng.choices(words, k=WORDS_PER_SECTION))}\n"
            for k in range(min(SECTIONS_PER_NOTE, sections - first))
        ]
        (root / f"filler-{note:05d}.md").write_text("\n".join(parts), encoding="utf-8", newline="")
