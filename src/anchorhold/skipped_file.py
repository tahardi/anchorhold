from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class SkipReason(StrEnum):
    ONLINE_ONLY = "online-only"
    CONFLICTED = "conflicted copy"
    NO_TEXT = "no text"
    PASSWORD = "password protected"
    DAMAGED = "damaged"
    TOO_LARGE = "too large"
    TOO_SLOW = "took too long"
    UNAVAILABLE = "temporarily unavailable"


@dataclass
class SkippedFile:
    vault: str
    path: str
    reason: SkipReason
    size: int
    mtime: float
