from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VaultConfig:
    name: str
    path: Path
    shared: bool = False
    recall: bool = True
