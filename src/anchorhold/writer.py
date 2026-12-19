"""Guard-railed note writes.

All writes are confined to .md files under the vault root: absolute paths,
`..` traversal, symlink escapes, hidden files/dirs, and excluded dirs are
rejected — anything the scanner wouldn't index can't be written, so a write
never produces an unsearchable note.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .config import NO_PRIVATE_VAULT, Config
from .vault_config import VaultConfig

MODES = ("create", "overwrite", "append")


class WriteError(ValueError):
    """A rejected write: bad path, bad mode, or a create/exists conflict."""


@dataclass
class WriteResult:
    vault: str
    path: str  # vault-relative posix path, as the indexer stores it
    abs_path: Path
    created: bool


def write_note(
    config: Config,
    path: str,
    content: str,
    mode: str = "create",
    vault: str | None = None,
) -> WriteResult:
    if mode not in MODES:
        raise WriteError(f"unknown mode {mode!r}; expected one of: {', '.join(MODES)}")
    target_vault = _vault(config, vault)
    rel = _resolve(config, target_vault.path, path)
    target = target_vault.path / rel

    existed = target.exists()
    if existed and not target.is_file():
        raise WriteError(f"path exists and is not a note: {rel.as_posix()}")
    if existed and mode == "create":
        raise WriteError(f"note already exists: {rel.as_posix()} (use overwrite or append)")

    target.parent.mkdir(parents=True, exist_ok=True)
    if mode == "append" and existed:
        old = target.read_bytes()
        sep = "" if not old or old.endswith(b"\n") else "\n"
        with open(target, "a", encoding="utf-8", newline="") as f:
            f.write(sep + content)
    else:
        target.write_text(content, encoding="utf-8", newline="")

    return WriteResult(vault=target_vault.name, path=rel.as_posix(), abs_path=target, created=not existed)


def _resolve(config: Config, root: Path, path: str) -> Path:
    """Validate a user-supplied path down to a safe vault-relative Path."""
    if not root.is_dir():
        raise WriteError(f"vault not found: {root}")
    if not path or not path.strip() or path.strip() in (".", ".."):
        raise WriteError("empty path")

    rel = Path(path.strip())
    if rel.is_absolute() or rel.anchor:
        raise WriteError("path must be vault-relative, not absolute")
    if not rel.suffix:
        rel = rel.with_suffix(".md")
    if rel.suffix.lower() != ".md":
        raise WriteError(f"only .md notes can be written, got: {rel.suffix}")

    excluded = set(config.exclude)
    for part in rel.parts:
        if part == "..":
            raise WriteError("path escapes the vault: '..' not allowed")
        if part.startswith("."):
            raise WriteError(f"hidden files/dirs are not indexed, refusing to write: {part}")
        if part in excluded:
            raise WriteError(f"excluded dir is not indexed, refusing to write: {part}")
        if part.startswith("~$"):
            raise WriteError(f"temporary Office files are not indexed, refusing to write: {part}")
    if "conflicted copy" in rel.name.lower():
        raise WriteError(f"conflicted copies are not indexed, refusing to write: {rel.name}")

    # '..' and hidden parts are gone; symlinks inside the vault are the one
    # remaining way out, which resolution catches.
    root = root.resolve()
    resolved = (root / rel).resolve()
    if not resolved.is_relative_to(root):
        raise WriteError("path escapes the vault (symlink)")
    if os.path.normcase(resolved) != os.path.normcase(root / rel):
        raise WriteError("links inside the vault are not indexed, refusing to write through one")
    return rel


def _vault(config: Config, name: str | None) -> VaultConfig:
    if name is None:
        write_vault = config.write_vault()
        if write_vault is None:
            raise WriteError(f"{NO_PRIVATE_VAULT}; naming a shared vault is required")
        return write_vault
    named = config.vault(name)
    if named is None:
        raise WriteError(f"writing note: no vault named: {name}")
    return named
