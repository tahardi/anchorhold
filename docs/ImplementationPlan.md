# anchorhold Implementation Plan

Status: living document. Update it as work lands. See `Specification.md` for
what the system must do.

> The original plan was lost. This version was reconstructed on 2026-12-14 from
> git history at commit `4bcda36` and the current code. Phases 1 to 4 record what
> was built. Phase 5 onward is proposed work and needs your review.

## Conventions

- All changes go through a pull request from a worktree branch. Nothing is
  committed to `main`.
- Run `make pre-pr` before every pushed commit (`make` targets arrive in phase 5).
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

Commit `284b113` "Initial anchorhold".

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

Commit `3ffe405` "Read notes from disk in get".

- [x] Add `reader.py`. `get` reads the file, not the index, so output is always current.
- [x] Remove stored full-text from `db.py`.
- [x] Add `tests/test_reader.py`.

## Phase 3: Keep the VM marker on section reads (done)

Commit `8093dd6` "[XENA-142] Show the xena-vm Warning on Section Reads of VM Notes".

Notes written by a Xena VM session start with an untrusted-input marker above the
first heading and carry the `xena-vm` tag. A heading-filtered read used to drop that marker.

- [x] Section reads keep the text above the first heading, in `reader.py`, CLI, and MCP.
- [x] `get` prints a `tags:` line under the header when the note has tags.
- [x] `get` reports "not found" instead of crashing when the index lists a deleted note.
- [x] Regression test that search hits on VM notes carry the `xena-vm` tag.
- [x] Tests in `test_reader.py`, `test_mcp_server.py`, `test_search.py`, plus a VM note in `conftest.py`.

## Phase 4: Windows support (done)

PR #1, commit `f5f9426`.

- [x] UTF-8 stdout and stderr in the CLI
- [x] Safe cron log truncation on Windows
- [x] `scripts/windows/register-index-task.ps1` registers the scheduled task
- [x] README Windows section
- [x] Tests in `tests/test_cli.py`

## Phase 5: Project hygiene (proposed)

Brings the repo in line with the workflow rules. No behavior change.

- [ ] Add `Makefile` with `format`, `lint`, `test`, and `pre-pr` (format, lint, test in order).
- [ ] Add `ruff` to the dev group and configure it in `pyproject.toml`.
  Line length 100. Fix existing violations (some lines in `indexer.py`, `cli.py`,
  and `chunker.py` exceed 100 characters).
- [ ] Add type hints to every function signature. Several are missing today.
- [ ] Bring existing tests to the `# given`, `# when`, `# then` layout, using
  `parametrize` for table-driven cases.
- [ ] Remove code comments and docstrings that the style guide forbids, if you want
  that applied to existing code. Needs your decision.
- [ ] Add a `.env` pattern to `.gitignore` if any secret ever enters the project.

Acceptance: `make pre-pr` passes on a clean checkout.

## Phase 6: Retrieval quality (proposed)

- [ ] Add a small evaluation set of query and expected-note pairs on the fixture vault.
- [ ] Record recall at 5 for keyword, semantic, and hybrid.
- [ ] Tune `RRF_K`, `CANDIDATES`, and chunk size only when the evaluation shows a gain.
- [ ] Evaluate a re-ranker. Adopt it only if it improves the evaluation and
  keeps latency acceptable.

## Phase 7: Vault awareness (proposed)

- [ ] Parse `[[wikilinks]]` and store a `links` table.
- [ ] Add backlink lookup to the CLI and MCP server.
- [ ] Use aliases in search so a note is found by any of its names.

## Phase 8: Operations (proposed)

- [ ] Add a schema migration path beyond version `1`.
- [ ] Optional filesystem watcher as an alternative to the scheduled job.
- [ ] Add CI that runs `make pre-pr` on pull requests.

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
| 2026-12-14 | Plan reconstructed from git history at `4bcda36`. Phases 5 to 8 proposed. |
