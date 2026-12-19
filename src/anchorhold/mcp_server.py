"""MCP server (stdio) exposing the same search core as the CLI.

The embedding model loads lazily on the first semantic search so server
startup stays well inside the MCP init timeout.
"""

from __future__ import annotations

import json
import sys

from mcp.server.fastmcp import FastMCP

from . import config as config_mod
from . import db as db_mod
from . import recall_log
from .embedder import Embedder
from .reader import ReadError, locate, read_note
from .recall import Recall

mcp = FastMCP("anchorhold")
_cfg = None
_conn = None
_embedder = Embedder()
_recall: Recall | None = None
READY_SECONDS = 4.0
OPEN_ERRORS = (config_mod.ConfigError, db_mod.RebuildError)


def _open() -> tuple[config_mod.Config, db_mod.Connection]:
    global _cfg, _conn
    if _conn is None:
        cfg = config_mod.load()
        _conn = db_mod.connect(cfg.db)
        _cfg = cfg
    return _cfg, _conn


@mcp.tool()
def anchorhold_search(
    query: str,
    limit: int = 8,
    mode: str = "hybrid",
    tags: list[str] | None = None,
    vault: str | None = None,
) -> str:
    """Search the user's Obsidian notes. Use this BEFORE grepping the vault.

    mode: "hybrid" (default), "keyword" (exact identifiers/names), or
    "semantic" (conceptual). vault limits the search to one vault; every
    result names its vault. Returns compact ranked snippets with token
    estimates — call anchorhold_get_note for the full text of a hit.
    """
    from . import search as search_mod

    try:
        cfg, conn = _open()
    except OPEN_ERRORS as e:
        return str(e)
    if vault and cfg.vault(vault) is None:
        return f"searching: no vault named: {vault}"
    results = search_mod.search(
        conn,
        query,
        limit=limit,
        mode=mode,
        tags=tags or [],
        vaults=[vault] if vault else None,
        embedder=_embedder,
    )
    if not results:
        return "no results"
    return json.dumps([r.to_dict() for r in results], indent=2)


@mcp.tool()
def anchorhold_get_note(path: str, heading: str | None = None, vault: str | None = None) -> str:
    """Fetch full text of one note by vault-relative path (unique suffix ok).

    Pass vault when the path matches notes in several vaults. Pass heading
    to fetch only the section whose heading path contains it, plus any text
    above the note's first heading. A tags: line follows the header when the
    note has tags.
    """
    try:
        cfg, conn = _open()
    except OPEN_ERRORS as e:
        return str(e)
    try:
        row, file = locate(conn, cfg, path, vault)
    except ReadError as e:
        return str(e)

    try:
        text = read_note(file, heading)
    except FileNotFoundError:
        return f"reading note: note not found: {path}"

    if text is None:
        return f"no section matching heading: {heading}"

    header = f"# {row['title']}  ({row['vault']}:{row['path']})"
    tags = json.loads(row["tags"])
    if tags:
        header += f"\ntags: {', '.join(tags)}"

    return f"{header}\n{text}"


@mcp.tool()
def anchorhold_write_note(path: str, content: str, mode: str = "create", vault: str | None = None) -> str:
    """Create or update a note in the user's Obsidian vault.

    Writes go to the user's private vault. Pass vault only when the user
    names a vault, such as a shared one. path is vault-relative (".md" added if missing); writes outside the
    vault, into hidden/excluded dirs, or to non-.md files are rejected.
    mode: "create" (default, fails if the note exists), "overwrite", or
    "append". The index refreshes immediately, so the note is searchable.
    """
    from . import indexer, writer

    try:
        cfg, conn = _open()
    except OPEN_ERRORS as e:
        return str(e)
    try:
        result = writer.write_note(cfg, path, content, mode=mode, vault=vault)
    except writer.WriteError as e:
        return f"rejected: {e}"
    stats = indexer.run(conn, cfg, embedder=_embedder)
    return json.dumps(
        {
            "vault": result.vault,
            "written": result.path,
            "created": result.created,
            "index": {"added": stats.added, "updated": stats.updated, "embedded": stats.embedded},
            "warnings": stats.warnings,
        }
    )


@mcp.tool()
def anchorhold_status() -> str:
    """Index freshness: note/chunk/embedding counts and last index time."""
    try:
        cfg, conn = _open()
    except OPEN_ERRORS as e:
        return str(e)
    info = db_mod.status(conn)
    write_vault = cfg.write_vault()
    info["vault"] = str(write_vault.path) if write_vault else None
    return json.dumps(info, indent=2)


@mcp.tool(structured_output=False)
def anchorhold_recall(prompt: str, session_id: str = "") -> str:
    """Called by the anchorhold plugin's prompt hook, not by Claude. Do not call this tool."""
    global _recall
    try:
        cfg, conn = _open()
        if not cfg.recall_enabled or not _embedder.ready_within(READY_SECONDS):
            return "{}"
        if _recall is None:
            _recall = Recall(cfg, _embedder)
        found = _recall.find(conn, prompt, session_id)
    except OPEN_ERRORS as e:
        print(f"recalling notes: {e}", file=sys.stderr)
        return "{}"
    except Exception as e:
        print(f"recalling notes: {type(e).__name__}", file=sys.stderr)
        return "{}"
    if found is None:
        return "{}"
    recall_log.write(session_id, found.hits)
    reply: dict = {
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": found.context},
    }
    if cfg.recall_notice:
        reply["systemMessage"] = found.notice
    return json.dumps(reply)


@mcp.tool(structured_output=False)
def anchorhold_recall_reset(session_id: str = "") -> str:
    """Called by the anchorhold plugin's session hook, not by Claude. Do not call this tool."""
    if _recall is not None:
        _recall.reset(session_id)
    return "{}"


def main() -> None:
    recall_log.prune()
    mcp.run()


if __name__ == "__main__":
    main()
