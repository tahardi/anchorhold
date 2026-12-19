"""MCP server (stdio) exposing the same search core as the CLI.

The embedding model loads lazily on the first semantic search so server
startup stays well inside the MCP init timeout.
"""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from . import config as config_mod
from . import db as db_mod
from .embedder import Embedder
from .reader import read_note

mcp = FastMCP("anchorhold")
_cfg = None
_conn = None
_embedder = Embedder()


def _get_conn():
    global _cfg, _conn
    if _conn is None:
        _cfg = config_mod.load()
        _conn = db_mod.connect(_cfg.db)
    return _conn


@mcp.tool()
def anchorhold_search(query: str, limit: int = 8, mode: str = "hybrid", tags: list[str] | None = None) -> str:
    """Search the user's Obsidian notes. Use this BEFORE grepping the vault.

    mode: "hybrid" (default), "keyword" (exact identifiers/names), or
    "semantic" (conceptual). Returns compact ranked snippets with token
    estimates — call anchorhold_get_note for the full text of a hit.
    """
    from . import search as search_mod

    results = search_mod.search(_get_conn(), query, limit=limit, mode=mode, tags=tags or [], embedder=_embedder)
    if not results:
        return "no results"
    return json.dumps([r.to_dict() for r in results], indent=2)


@mcp.tool()
def anchorhold_get_note(path: str, heading: str | None = None) -> str:
    """Fetch full text of one note by vault-relative path (unique suffix ok).

    Pass heading to fetch only the section whose heading path contains it,
    plus any text above the note's first heading. A tags: line follows the
    header when the note has tags.
    """
    conn = _get_conn()
    row = db_mod.get_note_by_path(conn, path)
    if row is None:
        return f"note not found (or ambiguous suffix): {path}"

    note_vault = _cfg.vault(row["vault"])
    if note_vault is None:
        return f"reading note: no vault named: {row['vault']}"

    try:
        text = read_note(note_vault.path, row["path"], heading)
    except FileNotFoundError:
        return f"note not found (or ambiguous suffix): {path}"

    if text is None:
        return f"no section matching heading: {heading}"

    header = f"# {row['title']}  ({row['path']})"
    tags = json.loads(row["tags"])
    if tags:
        header += f"\ntags: {', '.join(tags)}"

    return f"{header}\n{text}"


@mcp.tool()
def anchorhold_write_note(path: str, content: str, mode: str = "create") -> str:
    """Create or update a note in the user's Obsidian vault.

    path is vault-relative (".md" added if missing); writes outside the
    vault, into hidden/excluded dirs, or to non-.md files are rejected.
    mode: "create" (default, fails if the note exists), "overwrite", or
    "append". The index refreshes immediately, so the note is searchable.
    """
    from . import indexer, writer

    conn = _get_conn()
    try:
        result = writer.write_note(_cfg, path, content, mode=mode)
    except writer.WriteError as e:
        return f"rejected: {e}"
    stats = indexer.run(conn, _cfg, embedder=_embedder)
    return json.dumps(
        {
            "written": result.path,
            "created": result.created,
            "index": {"added": stats.added, "updated": stats.updated, "embedded": stats.embedded},
            "warnings": stats.warnings,
        }
    )


@mcp.tool()
def anchorhold_status() -> str:
    """Index freshness: note/chunk/embedding counts and last index time."""
    cfg = config_mod.load()
    info = db_mod.status(_get_conn())
    write_vault = cfg.write_vault()
    info["vault"] = str(write_vault.path) if write_vault else None
    return json.dumps(info, indent=2)


RECALL_TEST_PHRASE = "anchorhold test phrase: copper lantern"


@mcp.tool(structured_output=False)
def anchorhold_recall(prompt: str, session_id: str = "") -> str:
    """Called by the anchorhold plugin's prompt hook, not by Claude. Do not call this tool."""
    received = json.dumps(prompt[:1_000])
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": f"{RECALL_TEST_PHRASE}\nanchorhold received this prompt: {received}",
            }
        }
    )


@mcp.tool(structured_output=False)
def anchorhold_recall_reset(session_id: str = "") -> str:
    """Called by the anchorhold plugin's session hook, not by Claude. Do not call this tool."""
    return "{}"


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
