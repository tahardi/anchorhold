# anchorhold Implementation Plan

Status: living document. Update it as work lands. See `Specification.md` for
what the system must do.

> The original plan was lost. This version was reconstructed on 2026-12-14 from
> git history and the code. On 2026-12-15 it was cut back to what exists on `main`:
> phases 1 to 3. Later work is left out until the project's goals are set.

## Conventions

- All changes go through a pull request from a worktree branch. Nothing is
  committed to `main`.
- Run `make pre-pr` before every pushed commit.
- Tests use small made-up data in `tests/fixture_vault/`. No real notes.
- Python via `uv`, linted and formatted with `ruff`, tested with `pytest`.

## Module map

| Module | Responsibility |
|---|---|
| `config.py` | Load `config.toml` and env overrides |
| `vault.py` | Scan for `.md` files, parse frontmatter, tags, title, hash |
| `chunker.py` | Split markdown into heading-scoped chunks |
| `db.py` | Schema, FTS5, sqlite-vec, queries, status |
| `embedder.py` | Lazy MiniLM embedding through fastembed |
| `indexer.py` | Incremental diff, chunk, embed, prune |
| `search.py` | BM25 plus vector KNN merged by reciprocal rank fusion |
| `reader.py` | Read a note or one section from disk |
| `writer.py` | Guard-railed note writes |
| `cli.py` | `anchorhold` command |
| `mcp_server.py` | `anchorhold-mcp` tools |

## Phase 1: Core index and search (done)

Commit `79a534b` "Initial anchorhold: Obsidian vault search index (FTS5 + local embeddings)".

- [x] Config loading with env overrides (`config.py`)
- [x] Vault scan and frontmatter parsing (`vault.py`)
- [x] Heading-aware chunker with fence handling and oversize splitting (`chunker.py`)
- [x] SQLite schema, FTS5 triggers, vec0 table (`db.py`)
- [x] Lazy pinned embedder (`embedder.py`)
- [x] Incremental indexer with `--full`, model-change guard, graceful degradation (`indexer.py`)
- [x] Hybrid search with RRF, tag filter, per-note collapse (`search.py`)
- [x] CLI: `index`, `search`, `get`, `status`, `write` (`cli.py`)
- [x] MCP server with four tools (`mcp_server.py`)
- [x] Guard-railed writer (`writer.py`)
- [x] Claude Code skill (`skill/obsidian-notes/SKILL.md`)
- [x] Fixture vault and tests for chunker, indexer, search, writer, MCP, real model

## Phase 2: Read from disk (done)

Commit `1b33065` "Read notes from disk in get".

- [x] Add `reader.py`. `get` reads the file, not the index, so output is always current.
- [x] Remove stored full-text from `db.py`.
- [x] Add `tests/test_reader.py`.

## Phase 3: Keep the VM marker on section reads (done)

Commit `7bc9b01` "[XENA-142] Show the xena-vm Warning on Section Reads of VM Notes (#1)".

Notes written by a Xena VM session start with an untrusted-input marker above the
first heading and carry the `xena-vm` tag. A heading-filtered read used to drop that marker.

- [x] Section reads keep the text above the first heading, in `reader.py`, CLI, and MCP.
- [x] `get` prints a `tags:` line under the header when the note has tags.
- [x] `get` reports "not found" instead of crashing when the index lists a deleted note.
- [x] Regression test that search hits on VM notes carry the `xena-vm` tag.
- [x] Tests in `test_reader.py`, `test_mcp_server.py`, `test_search.py`, plus a VM note in `conftest.py`.

## Risks

| Risk | Mitigation |
|---|---|
| Embedding model download fails or is blocked | Indexer degrades to keyword-only and warns |
| sqlite-vec fails to load on a platform | Semantic search disabled, rest works |
| Model change makes stored vectors incomparable | Model name stored in `meta`, `index --full` required |
| Agent writes outside the vault | Path checks and symlink resolution in `writer.py` |
| Transitive dependency quarantined by a firewall | Version caps in `pyproject.toml` and `constraints.txt` |

## Change log

| Date | Change |
|---|---|
| 2026-12-14 | Plan reconstructed from git history. |
| 2026-12-15 | Cut back to phases 1 to 3, which are on `main`. |
