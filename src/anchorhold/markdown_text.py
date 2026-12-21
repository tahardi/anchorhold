from __future__ import annotations

import re

_FENCE = re.compile(r"^(\s{0,3})(`{3,}|~{3,})")


def code_flags(lines: list[str]) -> list[bool]:
    flags: list[bool] = []
    fence: str | None = None
    for line in lines:
        match = _FENCE.match(line)
        if match:
            marker = match.group(2)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            flags.append(True)
        else:
            flags.append(fence is not None)
    return flags


def outside_fences(text: str) -> str:
    lines = text.splitlines()
    flags = code_flags(lines)
    pairs = zip(lines, flags, strict=True)
    return "\n".join(line for line, in_code in pairs if not in_code)
