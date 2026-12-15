# anchorhold Specification

Status: living document. Update it whenever behavior changes.

> The original specification was lost. This version was reconstructed on
> 2026-12-14 from the code, tests, README, and git history. On 2026-12-15 it was cut back
> to describe only what exists on `main`. Anything marked **Unverified** could not be
> confirmed from the code.

## 1. Purpose

Give coding agents fast, cheap access to an Obsidian vault. anchorhold indexes
the vault into one SQLite file and exposes search, read, and write through a CLI
and an MCP server, so agents do not grep thousands of markdown files.

## 2. Goals and non-goals

Goals:

- Keyword and semantic search over a vault in milliseconds to low seconds.
- Fully local. No API calls after the one-time embedding model download.
- Incremental indexing. Edits, renames, and deletes keep the index correct.
- Token-conscious results: search returns snippets, `get` returns full text.
- Safe writes confined to the vault.
- Runs on Linux, macOS, and Windows. CI runs the tests on Linux and Windows.

Non-goals:

- No GUI and no Obsidian plugin.
- No remote or multi-user service.
- No indexing of non-markdown files.
- No parsing of wikilinks, backlinks, or Dataview queries.

## 3. Users and interfaces

| Interface | Entry point | Used by |
|---|---|---|
| CLI | `anchorhold` (`anchorhold.cli:main`) | Humans, agents via Bash, cron |
| MCP server | `anchorhold-mcp` (`anchorhold.mcp_server:main`) | Agents via MCP |
| Skill | `skill/obsidian-notes/SKILL.md` | Claude Code, teaches when to search |

The CLI and MCP server share the same core modules and return identical results.

## 4. Configuration

File: `~/.config/anchorhold/config.toml`. Environment variables override it.

| Key | Env override | Default | Meaning |
|---|---|---|---|
| `vault` | `ANCHORHOLD_VAULT` | none | Vault root. `~` is expanded. |
| `db` | `ANCHORHOLD_DB` | `~/.local/state/anchorhold/index.db` | SQLite file |
| `[index] exclude` | none | `.obsidian`, `.trash`, `.git`, `.smart-env` | Directory names to skip |
| `[search] default_limit` | none | `8` | Result count when not given |

A missing config file is not an error. A missing or nonexistent vault produces a
warning and an empty index run.

## 5. Data model

One SQLite database in WAL mode with foreign keys on. Schema version `1`.

- `meta(key, value)`: `schema_version`, `model`, `last_index_at`.
- `notes`: `id`, `path` (unique, vault-relative), `title`, `mtime`, `size`,
  `content_hash`, `tags` (JSON list), `aliases` (JSON list), `indexed_at`.
- `chunks`: `id`, `note_id` (cascade delete), `seq`, `heading_path`, `level`,
  `start_line`, `end_line`, `text`, `token_estimate`, `note_title`, `tags_text`.
- `chunks_fts`: FTS5 over `text`, `heading_path`, `note_title`, `tags_text`.
  External content table, `porter unicode61` tokenizer, kept in sync by
  insert, delete, and update triggers.
- `chunks_vec`: sqlite-vec `vec0` table, `float[384]`, cosine distance, keyed by
  chunk rowid. Created only when the sqlite-vec extension loads.

SQLite rows are the source of truth. Vectors are an optional accelerator.

## 6. Functional requirements

### 6.1 Vault scanning and parsing

- Walk the vault for `.md` files. Skip directories in the exclude list and
  hidden directories.
- Extract from YAML frontmatter: `tags`/`tag` and `aliases`/`alias` (comma string
  or list). Inline `#tags` in the body are also collected.
- Tags are lowercased, stripped of `#`, deduplicated, and sorted.
- Title comes from frontmatter `title`, then the first H1, then the file name stem.
- Compute a SHA-256 content hash per note. Invalid UTF-8 is replaced, not fatal.

### 6.2 Chunking

- Strip YAML frontmatter. An unterminated frontmatter block is treated as content.
- Split on ATX headings (`#` to `######`). Ignore headings inside fenced code blocks.
- Each chunk carries its full heading path, for example `Setup > Docker > Volumes`.
- Sections over 2000 characters are split at blank lines with 200 characters of overlap.
- Chunks record 1-based inclusive start and end lines.
- Token estimate is `len(text) // 4`.
- Known limits: setext headings and Obsidian `%%` comments are not special-cased.

### 6.3 Indexing

- Skip a note when its mtime and size match the database.
- When mtime or size differ, re-hash. If the hash matches, update only mtime and size.
- Re-chunk and re-embed changed notes. Each note is replaced in one transaction.
- Delete database notes whose files are gone. Deletes and renames prune the index.
- `--full` drops all notes and vectors and rebuilds.
- The embedding model name is stored in `meta`. If it differs from the current
  model and `--full` is not set, indexing stops with a warning.
- Embedding text is `"<title> > <heading path>\n<chunk text>"`, in batches of 512.
- Embedding failure (model download, init) degrades to keyword-only and logs a warning.
- Missing sqlite-vec disables semantic search and logs a warning.
- `--quiet` prints only when work happened.

### 6.4 Search

- Modes: `hybrid` (default), `keyword`, `semantic`.
- Keyword uses FTS5 BM25. The query is split into terms, each quoted and
  OR-joined, so punctuation cannot break the FTS5 syntax. Semantic uses vector KNN. Hybrid merges both with
  reciprocal rank fusion, `k = 60`, 50 candidates from each side.
- Tag filter: a note must have all requested tags (case-insensitive).
- By default, results collapse to the best chunk per note. `--chunks` disables this.
- Each result has: path, title, heading, score, 200-character snippet, token
  estimate, tags, and `matched_by` (`keyword`, `semantic`, or both).
- Aliases are stored with each note but are not used in search.
- `--keyword` never loads the embedding model.
- Semantic or hybrid search without vectors falls back to keyword results.

### 6.5 Read (`get`)

- Input is a vault-relative path. A unique suffix is accepted. An ambiguous or
  unknown path returns `note not found (or ambiguous suffix)`.
- Note text is read from disk, not from the index, so it is always current.
- `--heading` returns every section whose heading path contains the text
  (case-insensitive), plus any text above the first heading.
- A heading with no match returns `no section matching heading`.
- A note listed in the index but deleted from disk returns the same not-found reply.
- Notes written by a Xena VM session carry the `xena-vm` tag and an untrusted-input
  marker above the first heading. Section reads keep that marker, and the `tags:`
  line shows the tag, so agents can treat the note as untrusted.
- Output starts with `# <title>  (<path>)` and a `tags:` line when tags exist.
- `--json` returns path, title, tags, and sections.

### 6.6 Write

- Modes: `create` (default, fails if the note exists), `overwrite`, `append`
  (creates if missing).
- Only `.md` files. `.md` is added if missing.
- Rejected: absolute paths, `..`, symlink escapes, hidden directories, and
  excluded directories. If the indexer would not see the file, the write is refused.
- Content comes from `--content` or stdin.
- The note is reindexed immediately unless `--no-index` is set.

### 6.7 Status

Reports `notes`, `chunks`, `embedded_chunks`, `vector_search`, `schema_version`,
`model`, and `last_index_at`. The CLI also reports `vault`, `vault_exists`, and `db`. The MCP
server also reports `vault`. `--json` is available on the CLI.

## 7. CLI reference

```
anchorhold index  [--full] [--quiet]
anchorhold search QUERY [-n N] [--keyword | --semantic] [--tag T]... [--chunks] [--json]
anchorhold get    PATH [--heading H] [--json]
anchorhold status [--json]
anchorhold write  PATH [--content TEXT] [--overwrite | --append] [--no-index]
```

## 8. MCP tools

| Tool | Arguments | Notes |
|---|---|---|
| `anchorhold_search` | `query`, `limit=8`, `mode="hybrid"`, `tags` | Returns JSON, or `no results` |
| `anchorhold_get_note` | `path`, `heading` | Same behavior as `get` |
| `anchorhold_write_note` | `path`, `content`, `mode="create"` | Same guard rails as `write` |
| `anchorhold_status` | none | Index freshness and counts |

## 9. Non-functional requirements

- Python 3.11 or newer. Managed with `uv`. Formatted and linted with `ruff`
  (line length 120).
- Keyword search under 300 ms.
- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, ONNX
  through fastembed. The model is pinned. Changing it requires `index --full`.
- One DB file and no required daemon. A scheduled job keeps it fresh.
- The cron log truncates itself at 1 MB.
- Dependencies are capped in `pyproject.toml` and `constraints.txt` so they install
  behind package firewalls.
- No credentials are needed or stored.

## 10. Deployment

- Linux and macOS: cron every 15 minutes, wrapped in `flock` (see the README).
- Claude Code: register the MCP server with `claude mcp add --scope user`, and link
  `skill/obsidian-notes` into `~/.claude/skills/`.

## 11. Testing requirements

- `make pre-pr` runs format, lint, test, and vuln (a pip-audit check of the pinned packages).
  It must pass before every push.
- CI (`.github/workflows/ci.yml`) runs on every pull request and push to `main`. Jobs: `format`,
  `lint`, `vuln`, `secrets` (gitleaks), and `test` on Linux and Windows.
- `uv run pytest` runs offline and fast, using a fake embedder.
- `uv run pytest -m slow` runs the real-model smoke tests.
- Tests use the small made-up vault in `tests/fixture_vault/`.
- Covered areas: chunker, database, indexer, search, reader, writer, MCP server, and the real
  embedding model.

## 12. Open questions

- **Unverified:** the original specification may have listed features that were
  never built. Review this document and add or strike items.

## 13. Change log

| Date | Change |
|---|---|
| 2026-12-14 | Specification reconstructed from the code. |
| 2026-12-15 | Cut back to what exists on `main`. Later features are left out until the goals are set. |
