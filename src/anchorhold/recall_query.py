from __future__ import annotations

import re

MAX_CHARS = 1_000
MIN_WORDS = 3
COMMAND = re.compile(r"/[\w:.-]+(?=\s|$)")
SENTENCE_END = re.compile(r"[.!?](?=\s)")


def recall_query(prompt: str) -> str | None:
    text = prompt.strip()
    command = COMMAND.match(text)
    if command:
        text = text[command.end() :].strip()
    text = text[:MAX_CHARS]
    return text if len(text.split()) >= MIN_WORDS else None


def first_sentence(text: str) -> str:
    text = text.strip()
    end = SENTENCE_END.search(text)
    return text[: end.end()] if end else text
