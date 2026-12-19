from __future__ import annotations


class Debounce:
    def __init__(self, quiet: float = 2, longest: float = 30) -> None:
        self.quiet = quiet
        self.longest = longest
        self._first: float | None = None
        self._last: float | None = None

    def touch(self, now: float) -> None:
        if self._first is None:
            self._first = now
        self._last = now

    def due(self, now: float) -> bool:
        if self._first is None or self._last is None:
            return False
        return now - self._last >= self.quiet or now - self._first >= self.longest

    def clear(self) -> None:
        self._first = None
        self._last = None
