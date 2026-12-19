from __future__ import annotations

import re

MAX_CHARS = 1_000
MIN_WORDS = 3
COMMAND = re.compile(r"/[\w:.-]+(?=\s|$)")


def recall_query(prompt: str) -> str | None:
    text = prompt.strip()
    command = COMMAND.match(text)
    if command:
        text = text[command.end() :].strip()
    text = text[:MAX_CHARS]
    return text if len(text.split()) >= MIN_WORDS else None
