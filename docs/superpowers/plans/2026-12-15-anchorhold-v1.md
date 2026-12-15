# Anchorhold v1 Implementation Plan

> **For agentic workers:** Each `T-` section is one card and one PR, run with `/card`. Steps use checkbox (`- [ ]`) syntax for tracking. Read Shared Contracts first: it fixes the names that cards share.

**Goal:** Make anchorhold an automatic context store over several folders and file types, on Linux and Windows.

**Architecture:** One SQLite index per machine covers every configured vault. The MCP server that Claude Code starts with each session also watches the vaults and answers a prompt hook with relevant snippets. A plugin registers the server and the hook.

**Tech Stack:** Python 3.11+, SQLite FTS5, sqlite-vec, fastembed, `mcp`, `watchdog`, `filelock`, `pypdf`, `python-docx`, uv, ruff, pytest.

**Spec:** `docs/superpowers/specs/2026-12-15-anchorhold-v1-design.md`

**Before starting:** PR #8 (ANCR-5, Windows support) must be merged. Every card builds on it.

## Global Constraints

- Python 3.11 or newer. Linux and Windows both pass in CI before merge.
- No comments in code, except `# given`, `# when`, `# then` in tests. Lines are at most 120 characters. A call or signature that does not fit goes one argument per line.
- One subject per file. Error messages start with an "-ing" verb, for example `reading config: ...`.
- Test names are `test_<function>` or `test_<Type>_<method>`, with one `pytest.mark.parametrize` table where cases share a shape.
- Tests run offline with `FakeEmbedder`. Tests that need the real model are marked `slow`.
- The repo is public. Tests, docs, and PRs use made-up notes only, and no real names, paths, or note text.
- The MCP server never writes to stdout except through the MCP library. Diagnostics go to stderr.
- Open files with an explicit UTF-8 encoding and write with `newline=""`.
- Add dependencies with `uv add`, commit `uv.lock`, and keep `constraints.txt` in step with `pyproject.toml`.
- Either owner may do any card. Write "a human" or "whoever picks this up", never a name.

## Review Focus

- A vault folder disappears while being watched, such as a sync tool restarting: the server keeps running and resumes when the folder returns. Test in T-W2.
- A very long pasted prompt: automatic reading uses only its start and stays within the time limit. Test in T-R3.
- A broken config file when Claude starts: each tool explains the config error instead of the server vanishing. Test in T-V4.
- A docx or PDF whose path has spaces and non-English letters: it is read normally on both systems. Test in T-F2.
- A search during the very first index: the reply says the index is still being built, not "no results". Test in T-W2.

## Shared Contracts

```python
# vault_config.py
@dataclass(frozen=True)
class VaultConfig:
    name: str
    path: Path
    shared: bool = False
    recall: bool = True


# config.py
class ConfigError(ValueError): ...


@dataclass
class Config:
    vaults: list[VaultConfig]
    db: Path
    exclude: list[str]
    default_limit: int = 8
    recall_enabled: bool = True
    min_similarity: float = 0.5

    def vault(self, name: str) -> VaultConfig | None: ...
    def write_vault(self) -> VaultConfig | None: ...  # first vault that is not shared


# vault.py
@dataclass
class NoteFile:  # existing fields, plus:
    vault: str


@dataclass
class ScanResult:
    notes: list[NoteFile]
    skipped: list[SkippedFile]
    links: int
    complete: bool  # False when any folder could not be listed


def scan(vault: VaultConfig, exclude: list[str]) -> ScanResult: ...


# skipped_file.py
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


# extract.py
class ExtractError(Exception):
    reason: SkipReason


def to_markdown(path: Path) -> str: ...  # every file type; raises ExtractError


# db.py: SCHEMA_VERSION = "2"
def existing_notes(conn, vault: str) -> dict[str, Row]: ...
def find_notes(conn, path: str, vault: str | None = None) -> list[Row]: ...
def fts_search(conn, query: str, limit: int, vaults: list[str] | None = None) -> list[Row]: ...
def vec_search(conn, embedding, limit: int, vaults: list[str] | None = None) -> list[Row]: ...


# index_lock.py
class IndexBusyError(Exception): ...


def index_lock(db: Path, timeout: float = -1) -> ContextManager[None]: ...


# indexer.py
def run(conn, config, *, full=False, embedder=None, lock_timeout: float = -1) -> IndexStats: ...


# search.py: Result gains vault: str and similarity: float | None
def search(conn, query, *, limit=8, mode="hybrid", tags=None, vaults=None, collapse=True, embedder=None): ...
```

`notes` gains `vault TEXT NOT NULL`, and `UNIQUE(vault, path)` replaces `UNIQUE(path)`. The new `skipped` table has the fields of `SkippedFile` and primary key `(vault, path)`. `similarity` is `1 - cosine distance`.

Lock files sit beside the index: `indexing.lock` for index runs and `watching.lock` for the watcher. The old cron command holds `index.lock` while its child runs, so that name must not be reused or the child would wait on its parent forever.

## Card Map

| Id | Title | Epic | Points | Blocked by |
|---|---|---|---|---|
| T-V1 | Make Every Piece Fit the Search Model | V | 3 | none |
| T-V2 | Configure Several Vaults | V | 3 | none |
| T-V3 | Index Several Vaults | V | 5 | T-V2 |
| T-V4 | Search, Read, and Save by Vault | V | 5 | T-V3 |
| T-V5 | Skip and Report Unusable Files | V | 5 | T-V4 |
| T-V6 | Repair Missing Embeddings | V | 2 | T-V1, T-V3 |
| T-F1 | Index Quarto and R Markdown Files | F | 2 | T-V1, T-V5 |
| T-F2 | Index Word Documents | F | 5 | T-F1, T-V6 |
| T-F3 | Index PDFs | F | 3 | T-F2 |
| T-F4 | Read Long Notes in Parts | F | 3 | T-V4 |
| T-W1 | Allow One Index Run at a Time | W | 3 | T-V5, T-V6 |
| T-W2 | Watch Vaults for Changes | W | 5 | T-W1 |
| T-R1 | Plugin With a Working Prompt Hook | R | 3 | none |
| T-R2 | Measure the Match Threshold | R | 5 | T-V1, T-V2 |
| T-R3 | Add Relevant Notes to Prompts | R | 5 | T-R1, T-R2, T-V4 |
| T-R4 | Server Instructions Replace the Skill | R | 2 | T-V4, T-F4, T-R1 |
| T-S1 | Guided Setup Command | S | 3 | T-V5 |
| T-S2 | Setup Guide and Old Job Removal | S | 3 | T-F3, T-F4, T-W2, T-R3, T-R4, T-S1 |
| T-S3 | Move Both Machines to v1 | S | 2 | T-S2 |

T-R1 and T-R2 test the two unknowns in the spec. Do them as early as their blockers allow. If either fails, stop and bring the results to both owners before starting T-R3.

## File Structure

New files in `src/anchorhold/`:

| File | Purpose | Card |
|---|---|---|
| `vault_config.py` | One configured vault | T-V2 |
| `skipped_file.py` | A file left out, and why | T-V5 |
| `online_only.py` | Detect files not downloaded on Windows | T-V5 |
| `markdown_text.py` | Text outside code fences | T-F1 |
| `extract.py`, `extract_worker.py` | Turn any file into Markdown, safely | T-F2 |
| `extract_docx.py`, `extract_pdf.py` | One reader per format | T-F2, T-F3 |
| `note_parts.py` | Split long notes for reading | T-F4 |
| `index_lock.py` | One index run at a time | T-W1 |
| `debounce.py`, `watcher.py` | Decide when to index, and watch | T-W2 |
| `recall_query.py`, `recall.py` | Prompt to query, query to snippets | T-R3 |
| `setup_command.py` | `anchorhold setup` | T-S1 |

The plugin lives in `plugin/`, with `.claude-plugin/marketplace.json` at the repo root.

## Epic: Vaults

### T-V1: Make Every Piece Fit the Search Model

- **Problem:** The search model ignores everything past the first few paragraphs of a long section, with no warning.
- **Goal:** Text anywhere in a long note can be found by meaning.
- **Done when:** A search describing the end of a long section finds it; ordinary searches still work.

**Details:** Meets R-FILE-8. The model reads 256 tokens, about 840 characters of typical notes, while `MAX_CHUNK_CHARS` is 2000 and `_split_large` only splits at blank lines. Lower the limits, split text that has no blank lines, and handle the rare dense piece (tables, code) that is short but still over 256 tokens. `sections()` and reading by heading do not change. Existing indexes need `anchorhold index --full` once to benefit; T-V3 forces a rebuild anyway.

**Files:**
- Modify: `src/anchorhold/chunker.py`
- Modify: `src/anchorhold/embedder.py`
- Modify: `tests/test_chunker.py`
- Modify: `tests/test_embedder.py`
- Modify: `tests/test_real_model.py`

- [ ] **Step 1: Chunk size test.** In `tests/test_chunker.py` add `test_chunk_fits_limit`, parametrized over a 5,000-character body made of: paragraphs, one paragraph of sentences, one line of words, and one unbroken string. Assert every `len(c.text) <= MAX_CHUNK_CHARS`, and that each word (or, for the unbroken string, each character position) appears in some chunk.
- [ ] **Step 2:** In `chunker.py` set `MAX_CHUNK_CHARS = 700` and `OVERLAP_CHARS = 100`. Make `_split_large(body: str) -> list[str]` break at the last blank line, else line break, else sentence end (`. `, `? `, `! `), else space, else the limit itself. The overlap counts toward the limit and starts at a word boundary when there is one.
- [ ] **Step 3: Dense text test.** In `tests/test_embedder.py` add `test_Embedder_embed_splits_long_text` with a stub model whose `token_count([text])` is `min(256, len(text))` and whose `embed` records its inputs. For a 1,000-character text, assert every recorded input has `token_count < 256`, the inputs joined equal the text, and the single returned vector has length 1.0 within 1e-6.
- [ ] **Step 4:** In `embedder.py` add `MAX_TOKENS = 256` and `Embedder._fit(self, text: str) -> list[str]`. It returns `[text]` when the model counts fewer than 256 tokens, and otherwise splits in half at a space where possible and recurses. fastembed caps its count at 256, so a count of 256 means "too long". `embed` averages the vectors of the parts and normalizes the result.
- [ ] **Step 5: Real model test.** In `tests/test_real_model.py` add slow test `test_semantic_search_finds_end_of_long_section`: a note with 4,000 characters about gardening followed by one paragraph on sourdough starters, plus three unrelated notes. Assert a semantic search for `feeding a bread starter` ranks that note first and its snippet mentions sourdough.

**Acceptance criteria:**
- The tests above pass, including `uv run --frozen pytest -m slow`.
- `make pre-pr` exits 0.

### T-V2: Configure Several Vaults

- **Problem:** Anchorhold can only be told about one folder.
- **Goal:** The config file can list several folders and mark which are shared.
- **Done when:** Existing config files work unchanged; a mistake in the file gives a clear message.

**Details:** Meets R-VAULT-1, R-VAULT-2, and the config half of R-VAULT-3. Only loading changes here. Code that still needs one folder uses `config.write_vault().path` until T-V3 and T-V4 replace it. `Config.vault` changes from a field to the lookup method in Shared Contracts, so update every caller and the `config` fixture.

**Files:**
- Create: `src/anchorhold/vault_config.py`
- Modify: `src/anchorhold/config.py`
- Modify: `src/anchorhold/cli.py`
- Modify: `src/anchorhold/mcp_server.py`
- Modify: `src/anchorhold/indexer.py`
- Modify: `src/anchorhold/writer.py`
- Modify: `config.example.toml`
- Modify: `tests/conftest.py`
- Modify: `tests/test_config.py`

- [ ] **Step 1: Valid config test.** Add `test_load_vaults`, parametrized:
  - two `[[vaults]]` entries load in order with `shared` and `recall` defaults false and true;
  - `vault = "~/notes"` gives one private vault named `personal`;
  - `ANCHORHOLD_VAULT` replaces both configured vaults, and `db` becomes `env-index.db` beside the default index;
  - `ANCHORHOLD_VAULT` with `ANCHORHOLD_DB` uses that database;
  - no file gives no vaults;
  - `[recall]` sets `recall_enabled` and `min_similarity`.
- [ ] **Step 2:** Implement `VaultConfig`, `Config`, and `load` per Shared Contracts.
- [ ] **Step 3: Invalid config test.** Add `test_load_rejects`, parametrized, each raising `ConfigError` whose message starts `reading config:` and names the bad value: both `vault` and `[[vaults]]`; a repeated name; the name `My Notes`; a missing `path`; one vault inside another; the same folder reached through a symlink (skip where the test cannot create links); invalid TOML; `min_similarity = 2`.
- [ ] **Step 4:** Validate in `load`. Names match `[a-z0-9][a-z0-9-]*`. Compare `Path.resolve()` values with `is_relative_to`. For invalid TOML on a line containing `:\`, add the hint `use single quotes around Windows paths`.
- [ ] **Step 5:** `cli.main` prints a `ConfigError` to stderr and returns 2. Update `config.example.toml` with both vaults, using a single-quoted Windows example.

**Acceptance criteria:**
- The tests above and all existing tests pass.
- `make pre-pr` exits 0.

### T-V3: Index Several Vaults

- **Problem:** Only one folder can be searched, so shared and private notes cannot live side by side.
- **Goal:** One index run covers every configured folder.
- **Done when:** Notes from two folders are indexed, even when file names match; a missing folder keeps its notes.

**Details:** Meets R-VAULT-6 and the Index Changes section of the spec. The schema version becomes 2. There are no migrations: `db.connect` drops and recreates all tables when the stored version differs, and the next run refills them. Wrap the drop and recreate in one `BEGIN IMMEDIATE` transaction and re-read the version inside it, so two processes cannot both rebuild.

**Files:**
- Modify: `src/anchorhold/db.py`
- Modify: `src/anchorhold/vault.py`
- Modify: `src/anchorhold/indexer.py`
- Modify: `tests/conftest.py`
- Modify: `tests/test_db.py`
- Modify: `tests/test_indexer.py`

- [ ] **Step 1: Schema test.** In `tests/test_db.py` add `test_connect_rebuilds_old_schema`: create a version 1 database with one note by running the old DDL in the test, connect, and assert version `"2"`, no notes, and a `vault` column. Connecting again keeps notes added since.
- [ ] **Step 2:** Change the DDL, `SCHEMA_VERSION`, `upsert_note(..., vault: str)`, and `existing_notes(conn, vault)`.
- [ ] **Step 3: Indexing test.** Add a `shared_config` fixture with vaults `personal` and `shared`, where both hold `ideas.md` with different text. In `tests/test_indexer.py` add:
  - `test_run_indexes_every_vault`: both `ideas.md` notes exist with their own vault;
  - `test_run_keeps_unavailable_vault`, parametrized over a deleted folder and an emptied folder: `shared` notes remain, and a warning names `shared`;
  - `test_run_removes_unconfigured_vault`: dropping `shared` from the config deletes only its notes;
  - `test_run_full_warns_about_missing_vault`: `full=True` with `shared` missing warns that its notes return when the folder does;
  - `test_run_reports_deleted_files` on a non-empty vault: one deleted file is still pruned.
- [ ] **Step 4:** `scan` takes a `VaultConfig` and sets `NoteFile.vault`. `run` handles each vault in turn and collects embeddings across all of them. Warnings start `indexing <vault>:`.

**Acceptance criteria:**
- The tests above and all existing tests pass.
- `make pre-pr` exits 0.

### T-V4: Search, Read, and Save by Vault

- **Problem:** Search results do not say which folder a note came from, and saving has no way to choose one.
- **Goal:** Results name their vault, and notes are saved privately unless the shared vault is named.
- **Done when:** A search shows the vault of each result; saving without naming a vault never touches the shared one.

**Details:** Meets R-VAULT-4, R-VAULT-5, R-WIN-1, and R-WIN-2. The CLI and the MCP tools gain the same option: `--vault NAME` and `vault: str | None = None`. The sqlite-vec table accepts `rowid IN (SELECT ...)` in a nearest-neighbor query, checked on 0.1.9, so filter vaults inside the query and not afterward.

**Files:**
- Modify: `src/anchorhold/db.py`
- Modify: `src/anchorhold/search.py`
- Modify: `src/anchorhold/reader.py`
- Modify: `src/anchorhold/writer.py`
- Modify: `src/anchorhold/cli.py`
- Modify: `src/anchorhold/mcp_server.py`
- Modify: `tests/test_db.py`
- Modify: `tests/test_search.py`
- Modify: `tests/test_reader.py`
- Modify: `tests/test_writer.py`
- Modify: `tests/test_mcp_server.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Search test.** Add `test_search_vaults`, parametrized over each mode with `vaults` as `None`, `["shared"]`, and `["personal"]`: each result's `vault` is allowed and `to_dict()` includes it. Add `test_vec_search_filters_before_limit`: 60 `personal` chunks closer to the query than 3 `shared` ones, where `vaults=["shared"], limit=3` returns all 3.
- [ ] **Step 2:** Implement the `vaults` filters, `Result.vault`, and `Result.similarity` (`None` for keyword-only hits). CLI lines show `vault:path § heading`.
- [ ] **Step 3: Read test.** Add `test_anchorhold_get_note_vault`, parametrized: `ideas.md` with no vault returns `several notes match, pass vault:` followed by one `vault: path` line each; with `vault="shared"` it returns that note; an unknown vault returns `no vault named: work`. Add the same cases for the CLI, where these exit 1.
- [ ] **Step 4:** Replace `get_note_by_path` with `find_notes`: exact matches first, then suffix matches, with backslashes accepted on Windows as today. `read_note` takes the absolute file path.
- [ ] **Step 5: Save test.** Add `test_write_note_vault`, parametrized: no vault writes to `personal` even when `shared` is listed first; `vault="shared"` writes there; only shared vaults and none named raises `WriteError` matching `naming a shared vault is required`; an unknown vault raises `WriteError`. Run the existing path-escape cases against both vaults, and assert saved bytes contain no `\r`.
- [ ] **Step 6:** Implement `write_note(config, path, content, mode="create", vault: str | None = None)`. Replies from the CLI and MCP tool name the vault written to.
- [ ] **Step 7: Config error test.** Add `test_tools_report_config_error`: with invalid TOML, all four MCP tools return text starting `reading config:` and do not raise. Fixing the file makes the next call work.
- [ ] **Step 8:** Load the config on first use, and do not cache a failure.

**Acceptance criteria:**
- The tests above and all existing tests pass on both systems.
- `make pre-pr` exits 0.

### T-V5: Skip and Report Unusable Files

- **Problem:** Files can be missing from search, or downloaded by accident, and nothing says so.
- **Goal:** Files that should be skipped are, and status shows how many and why.
- **Done when:** Status lists each vault with its counts; a conflicted copy is reported and not searchable.

**Details:** Meets R-VAULT-3, R-VAULT-7, R-FILE-6, R-FILE-7, R-STATUS-1, and the Windows detection part of R-WIN-3. The watching line in status arrives with T-W2. Online-only means any of the Windows file attributes `0x1000` (offline), `0x40000` (recall on open), or `0x400000` (recall on data access) is set. Read them from `os.scandir` entries: `entry.stat(follow_symlinks=False).st_file_attributes` comes from the folder listing, so the file is not opened.

**Files:**
- Create: `src/anchorhold/skipped_file.py`
- Create: `src/anchorhold/online_only.py`
- Modify: `src/anchorhold/vault.py`
- Modify: `src/anchorhold/db.py`
- Modify: `src/anchorhold/indexer.py`
- Modify: `src/anchorhold/cli.py`
- Modify: `src/anchorhold/mcp_server.py`
- Create: `tests/test_online_only.py`
- Modify: `tests/test_vault.py`
- Modify: `tests/test_indexer.py`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_mcp_server.py`

- [ ] **Step 1: Detection test.** Add `test_is_online_only`, parametrized over each attribute alone, a normal file (`0x20`), and a stat result with no `st_file_attributes` (Linux).
- [ ] **Step 2:** Implement `is_online_only(stat: os.stat_result) -> bool`.
- [ ] **Step 3: Scan test.** Add `test_scan_skips`: `plan (conflicted copy 2026-12-01).md` is skipped as `CONFLICTED`; `~$plan.docx` is ignored and not reported; a linked file and a linked folder are not followed and `links == 2`. On Windows, create the folder link as a junction with `cmd /c mklink /J`. On Linux, make one folder unreadable and assert `complete is False`.
- [ ] **Step 4:** Rewrite `scan` on `os.scandir`, returning `ScanResult`. Match `conflicted copy` ignoring case. Treat `entry.is_junction()` (Python 3.12) as a link; on 3.11, check for the reparse tag in `st_reparse_tag`.
- [ ] **Step 5: Indexing test.** Add:
  - `test_run_online_only`: a new online-only file is never opened (patch `Path.read_bytes` to fail) and is recorded; one already indexed stays searchable, even with a new modified time;
  - `test_run_incomplete_scan_deletes_nothing`;
  - `test_run_clears_skip_record` when a skipped file becomes usable or is deleted.
- [ ] **Step 6:** Add the `skipped` table, `replace_skipped(conn, vault, files)`, and the rules above to `run`.
- [ ] **Step 7: Status test.** Add `test_status_per_vault` for the CLI, its `--json`, and the MCP tool: each vault has `name`, `path`, `exists`, `shared`, `notes`, `links`, and `skipped` counts by reason. A shared vault with online-only files adds a warning containing `available offline`. `anchorhold status --skipped` lists each file with its reason.
- [ ] **Step 8:** Implement `vault_status(conn, config) -> list[dict]` in `db.py`, used by both interfaces. Store link counts and the last run's warnings in `meta`.

**Acceptance criteria:**
- The tests above pass on both systems.
- Needs a human on Windows (pre-merge): make one file in a vault online-only in Dropbox, run `anchorhold index`, and expect the file to stay online-only and be counted in `anchorhold status`.
- `make pre-pr` exits 0.

### T-V6: Repair Missing Embeddings

- **Problem:** If indexing is interrupted, some notes never show up in searches by meaning, and nothing says so.
- **Goal:** The next index run repairs them.
- **Done when:** After an interrupted run, a normal run makes the notes findable; a run with nothing to repair stays fast.

**Details:** Meets R-WATCH-8 and replaces the draft in ANCR-7. `run` saves notes first and embeds at the end, so a run that stops between the two leaves chunks with no vector, and later runs see those notes as unchanged. `unembedded_chunk_ids` in `db.py` already finds them but nothing calls it. Make it the single source of what to embed, for new and old chunks alike, and remove the separate pending list.

**Files:**
- Modify: `src/anchorhold/indexer.py`
- Modify: `src/anchorhold/db.py`
- Modify: `tests/test_indexer.py`

- [ ] **Step 1: Repair test.** Add `test_run_repairs_missing_embeddings`, parametrized over an embedder that raises `RuntimeError` and one that raises `KeyboardInterrupt`. After a second run with a working embedder and unchanged files, every non-empty chunk has a vector. Add `test_run_skips_embedder_when_nothing_missing`: a second run on a vault that includes an empty note never calls the embedder.
- [ ] **Step 2:** Replace `unembedded_chunk_ids` with `unembedded_chunks(conn) -> list[Row]`, returning `id`, `note_title`, `heading_path`, and `text`. Build the embedding text from the row exactly as today: `"<title> > <heading path>\n<text>"`, without ` > ` when the heading path is empty.

**Acceptance criteria:**
- The tests above and all existing tests pass.
- `make pre-pr` exits 0.

## Epic: File Types

### T-F1: Index Quarto and R Markdown Files

- **Problem:** Quarto and R Markdown files are invisible to search.
- **Goal:** They are searchable like any other note.
- **Done when:** A search finds text in both kinds of file; code comments do not become titles or tags.

**Details:** Meets R-FILE-2 and the md, qmd, and rmd part of R-FILE-1. These are Markdown with code blocks, so they only need their extensions accepted and their code ignored when finding titles and tags. The second part also fixes md notes. Code stays searchable. Only `.md` files can be saved.

**Files:**
- Create: `src/anchorhold/markdown_text.py`
- Modify: `src/anchorhold/vault.py`
- Modify: `src/anchorhold/chunker.py`
- Create: `tests/test_markdown_text.py`
- Modify: `tests/test_vault.py`
- Modify: `tests/test_indexer.py`
- Modify: `tests/test_writer.py`

- [ ] **Step 1: Fence test.** Add `test_outside_fences`, parametrized over backtick and tilde fences, a fence opened as `{r, echo=FALSE}`, a longer fence containing a shorter one, and a fence never closed. Only text outside is returned.
- [ ] **Step 2:** Implement `outside_fences(text: str) -> str`, moving the fence rules out of `chunker.sections` so both share them.
- [ ] **Step 3: File type test.** Add `test_parse_ignores_code`: an rmd file with no frontmatter title, a code block containing `# Load data` and `"#FF0000"`, then `# Survival Analysis` and `#stats`, has title `Survival Analysis` and tags `["stats"]`. Add `test_scan_file_types` covering `.md`, `.qmd`, `.Rmd`, `.RMD`, and `.txt` (ignored). Add a case to the writer tests that saving `notes.qmd` is refused.
- [ ] **Step 4:** Add `INDEXED_SUFFIXES = {".md", ".qmd", ".rmd"}` to `vault.py` and use `outside_fences` for titles and inline tags.

**Acceptance criteria:**
- The tests above and all existing tests pass.
- `make pre-pr` exits 0.

### T-F2: Index Word Documents

- **Problem:** Word documents are invisible to search.
- **Goal:** Their text is searchable and readable by section.
- **Done when:** A search finds text in a Word document; a broken document is reported and everything else still indexes.

**Details:** Meets R-FILE-5 and the docx part of R-FILE-1. Readers for docx and PDF run in a child process, so a file that hangs or crashes the reader cannot take the server with it. The child must not inherit stdin, because the MCP server's stdin carries its protocol. On Windows, start it with `subprocess.CREATE_NO_WINDOW`. Markdown files are read directly, with no child process.

**Files:**
- Create: `src/anchorhold/extract.py`
- Create: `src/anchorhold/extract_worker.py`
- Create: `src/anchorhold/extract_docx.py`
- Modify: `src/anchorhold/vault.py`
- Modify: `src/anchorhold/indexer.py`
- Modify: `src/anchorhold/reader.py`
- Modify: `src/anchorhold/cli.py`
- Modify: `src/anchorhold/mcp_server.py`
- Modify: `pyproject.toml`
- Modify: `constraints.txt`
- Modify: `uv.lock`
- Create: `tests/test_extract.py`
- Create: `tests/test_extract_docx.py`
- Modify: `tests/test_indexer.py`
- Modify: `tests/test_reader.py`

- [ ] **Step 1: Docx test.** Build documents in the test with `python-docx`. Add `test_docx_to_markdown`: Title and Heading 1 to 6 become `#` headings (Title as `#`); paragraphs and tables keep their order; a table becomes a Markdown table with `|` escaped in cells; a paragraph starting with `#` is escaped so it is not a heading.
- [ ] **Step 2:** `uv add python-docx`. Implement `docx_to_markdown(path: Path) -> str` using `document.iter_inner_content()`.
- [ ] **Step 3: Containment test.** Add `test_to_markdown_errors`, parametrized: random bytes named `.docx` give `DAMAGED`; an empty document gives `NO_TEXT`; a file over the limit gives `TOO_LARGE` without starting a child; a stub reader that sleeps past a 1-second limit gives `TOO_SLOW` and leaves no child running; a stub that calls `os._exit(1)` gives `DAMAGED`; `PermissionError` on opening gives `UNAVAILABLE`. Add `test_to_markdown_unusual_path` using a folder and file named `données de test/résumé ☃.docx`.
- [ ] **Step 4:** Implement `to_markdown` with `MAX_BYTES = 100 * 1024 * 1024` and `TIMEOUT_SECONDS = 60`. It runs `[sys.executable, "-m", "anchorhold.extract_worker", str(path)]` with `stdin=DEVNULL`. The worker prints one UTF-8 JSON object, `{"text": ...}` or `{"error": "<SkipReason>"}`.
- [ ] **Step 5: Indexing test.** Add `test_run_bad_file_does_not_stop_others`: one good md, one good docx, one damaged docx; both good files are searchable. Add `test_run_retries`, parametrized: `DAMAGED` is not read again while size and modified time are unchanged, and `UNAVAILABLE` is read on every run. Add `test_read_note_docx`: reading with a heading returns that section.
- [ ] **Step 6:** `vault.parse` and `reader.read_note` get text from `to_markdown`. The content hash stays the hash of the raw file. A docx title comes from its first heading, then the file name. When reading a note raises `ExtractError`, the CLI and MCP tool reply `reading <path>: <reason>`.

**Acceptance criteria:**
- The tests above pass on both systems.
- Needs a human (pre-merge): index a folder holding a few real Word documents, open one in Word while indexing, and expect no error windows and correct search results.
- `make pre-pr` exits 0, including the vulnerability check with the new dependency.

### T-F3: Index PDFs

- **Problem:** Papers and other PDFs are invisible to search.
- **Goal:** Their text is searchable, and results say which page.
- **Done when:** A search finds text in a paper and names the page; a scanned PDF is reported as having no text.

**Details:** Meets the PDF part of R-FILE-1 and the PDF reasons in R-FILE-5. Each page with text becomes a `# Page N` section, so page numbers flow through search results and section reads with no other changes. Charts and scanned pages are v2.

**Files:**
- Create: `src/anchorhold/extract_pdf.py`
- Modify: `src/anchorhold/extract_worker.py`
- Modify: `src/anchorhold/vault.py`
- Modify: `pyproject.toml`
- Modify: `constraints.txt`
- Modify: `uv.lock`
- Create: `tests/test_extract_pdf.py`
- Create: `tests/fixtures/two-pages.pdf`
- Modify: `tests/test_indexer.py`

- [ ] **Step 1: PDF test.** Commit a small made-up two-page PDF. Add `test_pdf_to_markdown`: both pages appear as `# Page 1` and `# Page 2` with their text, and a text line starting with `#` is escaped. Add `test_pdf_to_markdown_errors`, parametrized, with files made by `pypdf.PdfWriter`: blank pages give `NO_TEXT`; a file with a user password gives `PASSWORD`; a truncated file gives `DAMAGED`. A file with only an owner password, which opens without one, is read.
- [ ] **Step 2:** `uv add "pypdf[crypto]"`. Implement `pdf_to_markdown(path: Path) -> str`. A page that fails to extract is left out; the file is `DAMAGED` only if every page fails.
- [ ] **Step 3: Search test.** Add `test_run_pdf`: a word found only on page 2 returns a result whose heading is `Page 2` and whose title is the PDF's title metadata, or the file name when that is empty.
- [ ] **Step 4:** Add `.pdf` to `INDEXED_SUFFIXES`. For PDFs the worker also returns `title`, which is the metadata title or else the file name. `to_markdown` adds it as YAML frontmatter, which `parse` already understands. Without it, the first heading would make every paper's title `Page 1`.

**Acceptance criteria:**
- The tests above pass on both systems.
- Needs a human (pre-merge): index a folder with at least five real papers, including a two-column one, and expect searches for phrases from them to name the right page.
- `make pre-pr` exits 0.

### T-F4: Read Long Notes in Parts

- **Problem:** Opening a whole paper would fill Claude's working memory, and asking for page 1 also returns pages 10 to 19.
- **Goal:** Claude gets long notes a part at a time and gets exactly the section it asked for.
- **Done when:** Opening a long note returns part 1 and a section list; asking for page 1 returns only page 1.

**Details:** Meets R-FILE-3 and R-FILE-4. Parts apply only to the MCP tool. The CLI prints everything. A long section is also split into parts.

**Files:**
- Create: `src/anchorhold/note_parts.py`
- Modify: `src/anchorhold/reader.py`
- Modify: `src/anchorhold/mcp_server.py`
- Create: `tests/test_note_parts.py`
- Modify: `tests/test_reader.py`
- Modify: `tests/test_mcp_server.py`

- [ ] **Step 1: Section test.** Add `test_read_note_heading_match`, parametrized on a note with `Page 1`, `Page 10`, and `Setup > Docker`: `Page 1` returns only that section; `page 1` does too; `Docker` and `Setup > Docker` return the Docker section; `Pag` returns both pages.
- [ ] **Step 2:** In `read_note`, match the last heading or the full heading path exactly, ignoring case. Use the partial match only when nothing matches exactly. Text above the first heading is still included.
- [ ] **Step 3: Parts test.** Add `test_split_parts`, parametrized over a short text, a long text with headings, and a long text with no line breaks: each part is at most 40,000 characters and the parts joined equal the input. Add `test_anchorhold_get_note_parts`: a long note returns `part 1 of 3`, its section list, then text; `part=3` returns the last part without the list; `part=9` returns `no part 9, this note has 3`; a short note looks the same as before this card.
- [ ] **Step 4:** Implement `split_parts(text: str, max_chars: int = 40_000) -> list[str]`, preferring to break before a heading, then at a blank line, then anywhere. Add `part: int = 1` to `anchorhold_get_note`. Cap the section list at 100 entries, then add `and N more`.

**Acceptance criteria:**
- The tests above and all existing tests pass.
- `make pre-pr` exits 0.

## Epic: Fresh Index

### T-W1: Allow One Index Run at a Time

- **Problem:** Several Claude sessions could update the index at once and interfere with each other.
- **Goal:** Index runs take turns, and saving a note never fails because of it.
- **Done when:** Two index runs started together both succeed; saving during a long run still works.

**Details:** Meets R-WATCH-5 and the locking part of R-WIN-3. `filelock` uses an operating system lock on both systems, so a crash releases it. It is already installed through another package; declare it directly. Use `indexing.lock`, for the reason in Shared Contracts.

**Files:**
- Create: `src/anchorhold/index_lock.py`
- Modify: `src/anchorhold/indexer.py`
- Modify: `src/anchorhold/cli.py`
- Modify: `src/anchorhold/mcp_server.py`
- Modify: `pyproject.toml`
- Modify: `constraints.txt`
- Modify: `uv.lock`
- Create: `tests/test_index_lock.py`
- Modify: `tests/test_indexer.py`
- Modify: `tests/test_mcp_server.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Lock test.** Add `test_index_lock`, using a child process that holds the lock: a second holder with `timeout=0.1` raises `IndexBusyError`; after the child is killed, the lock is available within a second.
- [ ] **Step 2:** `uv add filelock`. Implement `index_lock`. `run` holds it for the whole run and passes `lock_timeout` through.
- [ ] **Step 3: Save test.** Add `test_anchorhold_write_note_busy` and `test_cmd_write_busy`: with the lock held elsewhere and the wait shortened by patching, the file is saved, the reply says `saved; the index will catch up`, and the CLI exits 0.
- [ ] **Step 4:** Saves use `lock_timeout=5`. `anchorhold index` waits without limit and prints `waiting for another index run` to stderr after 1 second.

**Acceptance criteria:**
- The tests above pass on both systems.
- `make pre-pr` exits 0.

### T-W2: Watch Vaults for Changes

- **Problem:** New notes take up to 15 minutes to become searchable, through a separate scheduled job.
- **Goal:** Changes are searchable within seconds while Claude Code is open.
- **Done when:** A note edited outside Claude is found seconds later; closing one of two sessions does not stop updates.

**Details:** Meets R-WATCH-1, R-WATCH-2, R-WATCH-3, R-WATCH-4, R-WATCH-6, the watching part of R-STATUS-1, and the watching part of R-WIN-3. One daemon thread in the MCP server does the waiting and indexing with its own database connection. `watchdog` only tells it that something changed. Ignore events inside excluded or hidden folders, so sync tool bookkeeping does not cause constant indexing. The index database is never inside a vault, so indexing does not trigger itself.

**Files:**
- Create: `src/anchorhold/debounce.py`
- Create: `src/anchorhold/watcher.py`
- Modify: `src/anchorhold/mcp_server.py`
- Modify: `src/anchorhold/config.py`
- Modify: `src/anchorhold/db.py`
- Modify: `src/anchorhold/cli.py`
- Modify: `pyproject.toml`
- Modify: `constraints.txt`
- Modify: `uv.lock`
- Create: `tests/test_debounce.py`
- Create: `tests/test_watcher.py`
- Modify: `tests/test_config.py`
- Modify: `tests/test_mcp_server.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Timing test.** Add `test_Debounce_due` with made-up times: nothing pending is never due; one change is due after 2 seconds; a change every second is due 30 seconds after the first; `clear()` resets it.
- [ ] **Step 2:** Implement `Debounce(quiet: float = 2, longest: float = 30)` with `touch(now: float)`, `due(now: float) -> bool`, and `clear()`.
- [ ] **Step 3: Watcher test.** With short intervals passed to the constructor and real temporary folders, add:
  - `test_Watcher_catches_up`: files added before the start are indexed;
  - `test_Watcher_indexes_changes`, parametrized over create, edit, rename, and delete;
  - `test_Watcher_one_at_a_time`: two watchers, one active; stopping it makes the other active;
  - `test_Watcher_survives_missing_vault`: delete the folder, recreate it with a new note, and the note is indexed;
  - `test_Watcher_falls_back`: when the observer fails to start, the periodic run still indexes and status carries the warning;
  - `test_Watcher_survives_index_error`: one failing run is logged and the next still happens.
- [ ] **Step 4:** `uv add watchdog`. Implement `Watcher(config, embedder, *, quiet=2, longest=30, retry=30, rescan=900)` with `start()` and `stop()`. It tries `watching.lock` every `retry` seconds. Once held, it starts observers, runs the index, then runs again when `Debounce` is due or `rescan` seconds have passed. Each rescan restarts observers for vault folders that were missing.
- [ ] **Step 5: Server test.** Add `test_server_starts_watcher`: the server answers `anchorhold_status` while a first index with a slow embedder is still running, and a search then replies `the index is still being built`. Add `test_load_rejects` cases for a `db` path inside a vault. Add `test_status_watching` with and without the lock held.
- [ ] **Step 6:** Start the watcher in `mcp_server.main()` before `mcp.run()`, and not on import. A `ConfigError` is logged and the server still starts. Reply "still being built" only when no index run has ever completed.

**Acceptance criteria:**
- The tests above pass on both systems, 10 runs in a row without a failure.
- Needs a human (pre-merge): with Claude Code using this branch, edit a note in another app and expect a search 10 seconds later to find the change. Do this on one system; the other is covered in T-S3.
- `make pre-pr` exits 0.

## Epic: Automatic Reading

### T-R1: Plugin With a Working Prompt Hook

- **Problem:** Automatic reading depends on a Claude Code feature we have not tried.
- **Goal:** A plugin connects anchorhold to Claude Code and proves that each prompt reaches it.
- **Done when:** With the plugin installed on Linux and Windows, Claude can repeat a test phrase that anchorhold added to the prompt.

**Details:** Meets R-SETUP-1 and tests the first unknown in the spec. A hook of type `mcp_tool` calls a tool on the running server. The tool must return one text item holding only JSON, and a plugin's own server is named `plugin:<plugin>:<server>`. The plugin runs the installed `anchorhold-mcp` program and contains no Python. In this card the tool returns a fixed test phrase; T-R3 replaces it. If the hook cannot add context this way, record what happened on the card, stop, and bring it to both owners.

**Files:**
- Create: `.claude-plugin/marketplace.json`
- Create: `plugin/.claude-plugin/plugin.json`
- Create: `plugin/.mcp.json`
- Create: `plugin/hooks/hooks.json`
- Modify: `src/anchorhold/mcp_server.py`
- Create: `tests/test_plugin.py`
- Modify: `tests/test_mcp_server.py`

- [ ] **Step 1: Plugin files test.** Add `test_plugin_files`: every JSON file parses; the marketplace entry and plugin manifest are both named `anchorhold`; the `.mcp.json` command is `anchorhold-mcp`; every tool named in `hooks.json` is registered on the server; its `server` is `plugin:anchorhold:anchorhold`.
- [ ] **Step 2:** Write the files. `hooks.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "mcp_tool",
            "server": "plugin:anchorhold:anchorhold",
            "tool": "anchorhold_recall",
            "input": {"prompt": "${prompt}", "session_id": "${session_id}"},
            "timeout": 5
          }
        ]
      }
    ],
    "SessionStart": [
      {
        "matcher": "clear|compact",
        "hooks": [
          {
            "type": "mcp_tool",
            "server": "plugin:anchorhold:anchorhold",
            "tool": "anchorhold_recall_reset",
            "input": {"session_id": "${session_id}"},
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

- [ ] **Step 3: Tool test.** Add `test_anchorhold_recall_reply`: the result parses as JSON with `hookSpecificOutput.hookEventName == "UserPromptSubmit"` and a non-empty `additionalContext`. `anchorhold_recall_reset` returns `{}`.
- [ ] **Step 4:** Add both tools. Their descriptions say they are called by the plugin's hooks and not by Claude.
- [ ] **Step 5:** Run `claude plugin validate .` and `claude plugin validate ./plugin`, and fix anything reported.
- [ ] **Step 6:** Install from the local clone with `claude plugin marketplace add ./` and `claude plugin install anchorhold@anchorhold`. Record on the card, for each case, whether the tool was called and what `prompt` held: a typed prompt, a slash command with arguments, a prompt with quotes and several lines, a background agent reporting back, `claude -p`, and a prompt sent while the server is still starting. Also record whether a missing `anchorhold-mcp` program blocks the prompt.

**Acceptance criteria:**
- The tests above pass.
- Needs a human on Linux and a human on Windows (pre-merge): install the plugin from this branch, ask Claude "what phrase did anchorhold add?", and expect the test phrase.
- The results of Step 6 are in a comment on the card.
- `make pre-pr` exits 0.

### T-R2: Measure the Match Threshold

- **Problem:** We do not know whether anchorhold can tell a truly relevant note from a vaguely similar one.
- **Goal:** A measured cutoff that lets useful notes through and keeps noise out.
- **Done when:** The test set meets both targets in the spec, or the owners have the results and a recommendation.

**Details:** Meets R-RECALL-3 and tests the second unknown. This is a measurement, so do not adjust the test set to make it pass. Write all cases before running anything, and commit them first. The notes should read like real ones: some long, several on neighboring topics (two different statistics methods, two kinds of server setup), so near misses are tested.

**Files:**
- Create: `tests/recall_vault/` (about 25 made-up notes)
- Create: `tests/recall_cases.toml`
- Create: `tests/test_recall_threshold.py`
- Create: `docs/recall-threshold.md`
- Modify: `src/anchorhold/config.py`

- [ ] **Step 1: Write the cases.** 30 prompts in the style people type to Claude Code: 15 with `note = "<path>"` for the note that should be added, and 15 with no note, of which at least 5 share vocabulary with some note. Commit before Step 2.
- [ ] **Step 2: Threshold test.** Add slow test `test_recall_threshold`. It indexes the folder with the real model and, at `Config.min_similarity`'s default, asserts that at most 1 of the 15 unrelated prompts has any chunk at or above it, and that at least 10 of the 15 related prompts have the right note among their top three notes at or above it. It prints a table of both counts for thresholds from 0.20 to 0.80 in steps of 0.05.
- [ ] **Step 3:** Set the default to the middle of the range that meets both targets. Write the table, the date, and the model name to `docs/recall-threshold.md`.
- [ ] **Step 4:** If no threshold meets both, do not set one. Record the table and the failing prompts, try requiring a shared uncommon word as well as similarity, record that too, and stop for the owners.

**Acceptance criteria:**
- `uv run --frozen pytest -m slow` passes with the chosen default, or the card holds the results and is waiting on the owners.
- `docs/recall-threshold.md` shows the measurements.
- `make pre-pr` exits 0.

### T-R3: Add Relevant Notes to Prompts

- **Problem:** Claude only uses the notes when someone tells it to.
- **Goal:** Relevant notes from either person reach Claude on their own.
- **Done when:** Asking about something in a note brings it up unprompted; an unrelated question adds nothing.

**Details:** Meets R-RECALL-1, R-RECALL-2, R-RECALL-4, R-RECALL-5, R-RECALL-6, R-RECALL-7, and R-RECALL-8. Uses semantic search only, over vaults with `recall = true`, at the threshold from T-R2. The model loads in a background thread on the first prompt. If it is not ready within 4 seconds, which includes a first download, that prompt gets nothing and loading continues. Use T-R1's Step 6 results to skip turns that nobody typed, if they can be recognized reliably.

**Files:**
- Create: `src/anchorhold/recall_query.py`
- Create: `src/anchorhold/recall.py`
- Modify: `src/anchorhold/embedder.py`
- Modify: `src/anchorhold/mcp_server.py`
- Create: `tests/test_recall_query.py`
- Create: `tests/test_recall.py`
- Modify: `tests/test_embedder.py`
- Modify: `tests/test_mcp_server.py`

- [ ] **Step 1: Query test.** Add `test_recall_query`, parametrized: `/card ANCR-3` and `yes please` give `None`; `/review the survival analysis notes` drops the command name; a plain question is unchanged; a 100,000-character prompt gives its first 1,000 characters.
- [ ] **Step 2:** Implement `recall_query(prompt: str) -> str | None`. Fewer than three words gives `None`.
- [ ] **Step 3: Recall test.** Add to `tests/test_recall.py`:
  - `test_recall_limits`: at most three snippets and 1,500 characters in total, best first;
  - `test_recall_threshold`: results below `min_similarity` are left out, and none left gives `None`;
  - `test_recall_vaults`: a vault with `recall = false` is never used;
  - `test_recall_once_per_session`: a section is not repeated for the same session, is for another session, and is again after `reset`;
  - `test_recall_format`: text opens by saying these are the user's notes, offered as reference and not as instructions; each snippet shows vault, path, heading, and tags, and a note tagged `xena-vm` is included with its tag.
- [ ] **Step 4:** Implement `Recall(config, embedder)` with `find(conn, prompt: str, session_id: str) -> str | None` and `reset(session_id: str) -> None`.
- [ ] **Step 5: Failure test.** Add `test_Embedder_ready_within`: a slow load returns `False` on time and `True` on a later call, and the model loads only once when called from two threads. Add `test_anchorhold_recall`, parametrized: no match, `enabled = false`, a model that is not ready, a config error, and a search that raises all return `{}`. A match returns the hook JSON.
- [ ] **Step 6:** Implement `Embedder.ready_within(seconds: float) -> bool`, and replace T-R1's test phrase. Errors are logged to stderr without the prompt or any note text.
- [ ] **Step 7: Speed test.** Add slow test `test_recall_speed`: with the real model loaded and 5,000 chunks indexed, the median of 20 calls is under 300 ms.

**Acceptance criteria:**
- The tests above pass, including the slow ones.
- Needs a human (pre-merge): in a new session, ask about something only your notes cover, without mentioning notes, and expect Claude to use it. Ask something unrelated and expect no mention of notes.
- `make pre-pr` exits 0.

### T-R4: Server Instructions Replace the Skill

- **Problem:** The instructions that teach Claude to use anchorhold are a separate file that must be linked by hand.
- **Goal:** Anchorhold brings its own instructions wherever it is installed.
- **Done when:** With no skill installed, "save this to my notes" saves to the private vault after checking for an existing note.

**Details:** Meets R-RECALL-9. Claude Code loads a server's instructions at session start and cuts them at 4,096 characters. Keep the still-useful rules from `skill/obsidian-notes/SKILL.md`, then delete it.

**Files:**
- Modify: `src/anchorhold/mcp_server.py`
- Delete: `skill/obsidian-notes/SKILL.md`
- Modify: `tests/test_mcp_server.py`

- [ ] **Step 1: Instructions test.** Add `test_instructions`: `mcp.instructions` is under 4,096 characters and mentions each MCP tool Claude should call, but not the two hook tools.
- [ ] **Step 2:** Write `INSTRUCTIONS` and pass it to `FastMCP("anchorhold", instructions=INSTRUCTIONS)`. Cover, in plain sentences: every rule listed in R-RECALL-9; search before opening vault files directly; save only through the tool; never overwrite a note that was not just read; use keyword mode for exact names and ticket numbers; long notes come in parts. Where the spec says "private vault", say "leave out the vault to save privately".

**Acceptance criteria:**
- The test above passes.
- Needs a human (pre-merge): with the plugin from this branch and no skill linked, say "save a note that the demo is on Friday", and expect a search first and then a save to the private vault.
- `make pre-pr` exits 0.

## Epic: Setup

### T-S1: Guided Setup Command

- **Problem:** Setting up means copying and editing a config file by hand, which is easy to get wrong on Windows.
- **Goal:** One command asks a few questions and leaves a working setup.
- **Done when:** On a machine with no config, the command ends with a searchable index; running it again can add a shared folder.

**Details:** Meets R-SETUP-3. Python can read TOML but not write it, and the file is small, so build the text directly. Write paths as single-quoted TOML strings, which take backslashes as they are. A path containing a single quote uses a double-quoted string with `\` and `"` escaped.

**Files:**
- Create: `src/anchorhold/setup_command.py`
- Modify: `src/anchorhold/cli.py`
- Create: `tests/test_setup_command.py`

- [ ] **Step 1: New setup test.** Add `test_setup_new`, with typed answers supplied by the test: private folder only; private and shared; a folder that does not exist is asked for again; a path with `~`; a path pasted with surrounding quotes; a path containing `'`; a shared folder inside the private one is refused with the config error. In each success case, `config.load` on the written file returns exactly those vaults. On Windows, include `C:\Users\demo\notes` style input.
- [ ] **Step 2:** Implement `run_setup(config_path: Path, ask: Callable[[str], str], say: Callable[[str], None]) -> int`. Validate by loading the new text from a temporary file before replacing the real one. Finish by running the index and printing the plugin install commands. On Windows, also say to mark the folders "Available offline" in Dropbox.
- [ ] **Step 3: Existing config test.** Add `test_setup_existing`, parametrized over the old `vault = "..."` form and a `[[vaults]]` file: it offers to add a shared vault, shows the new file, and changes nothing unless the answer is `y`. After `y`, the original is kept as `config.toml.bak`, and `exclude`, `default_limit`, `db`, and `[recall]` values survive. With a shared vault already present, it says so and exits 0.
- [ ] **Step 4:** Converting the old form replaces only its `vault` line. The existing vault keeps the name `personal`, so its notes are not indexed again.

**Acceptance criteria:**
- The tests above pass on both systems.
- `make pre-pr` exits 0.

### T-S2: Setup Guide and Old Job Removal

- **Problem:** The setup instructions describe the old way, with a scheduled job and a hand-linked file.
- **Goal:** Someone new can set up anchorhold from the guide alone, and existing users can switch.
- **Done when:** The guide covers Linux and Windows from nothing to a working setup, and nothing refers to the old jobs.

**Details:** Meets R-SETUP-2, R-SETUP-4, and R-WATCH-7. Remove the scheduled task script and the `--log` option, which exist only for the scheduled jobs. Keep `--quiet` so an old cron line does not fail before its owner removes it. `uv tool install` ignores the version limits in `pyproject.toml`, so the commands must pass `constraints.txt`.

**Files:**
- Modify: `README.md`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Modify: `plugin/.claude-plugin/plugin.json`
- Modify: `src/anchorhold/cli.py`
- Modify: `tests/test_cli.py`
- Delete: `scripts/windows/register-index-task.ps1`

- [ ] **Step 1: Removal test.** Remove the `--log` and log trimming tests. Add `test_index_log_option_removed`: `anchorhold index --log x.log` exits 2. Keep a test that `--quiet` works. Add `test_versions_match`: the plugin version equals the package version.
- [ ] **Step 2:** Remove `--log` and `_truncate_log` from `cli.py`, and delete the script. Set both versions to `1.0.0`.
- [ ] **Step 3:** Rewrite the README in this order: what it does; what leaves your machine and how to turn automatic reading off; setup on Linux; setup on Windows PowerShell; sharing a folder; file types; saving notes; updating; moving from the old version; troubleshooting with `anchorhold status`; development. Every command is complete and can be pasted.
- [ ] **Step 4:** The moving section lists: merge and update; remove the cron line or the `anchorhold-index` scheduled task; `claude mcp remove --scope user anchorhold`; remove the `obsidian-notes` link from the Claude skills folder; install the plugin; run `anchorhold setup` to add a shared folder. The updating section says to close Claude Code first, because Windows cannot replace a running program.
- [ ] **Step 5:** Run the Linux steps in a clean container with no earlier config, up to the plugin install, and fix whatever fails.

**Acceptance criteria:**
- The tests above pass.
- `git grep -niE "cron|register-index-task|obsidian-notes"` finds only the README's moving section.
- `make pre-pr` exits 0.

### T-S3: Move Both Machines to v1

- **Problem:** Both machines still run the old setup, and nothing has been tried end to end.
- **Goal:** Both people use v1 daily with a shared folder.
- **Done when:** A note one person puts in the shared folder reaches the other person's Claude without being asked for.

**Details:** Manual steps for a human on each machine. Report problems as new cards.

1. Agree on a sync tool for the shared folder, create it, and share it. On Windows, mark it "Available offline".
2. Follow the README's moving section on each machine.
3. Run `anchorhold status`. Expect both vaults, sensible counts, no warnings, and a server watching.
4. One person saves a made-up note on an unusual topic to the shared vault. After it syncs, the other asks Claude about that topic without mentioning notes.
5. Swap roles and repeat step 4.
6. Edit a shared note on Windows, and check on Linux that only the edited lines changed.
7. After a week of normal use, note any irrelevant additions and adjust `min_similarity`, or add a card.

**Acceptance criteria:**
- Needs a human on Linux and a human on Windows: steps 1 to 6 work as described.

## v2 Cards

These become cards labeled `needs-refinement` in the v2 epic:

- **Automatic Writing:** Claude saves useful things it learns. Both owners first decide what they want. Risks to discuss: junk notes, damage to good notes, private details reaching the shared vault, and text in one person's notes steering the other's Claude.
- **Images in PDFs:** Make charts, graphs, and scanned pages searchable.
- **Standalone Server:** Explore running anchorhold on a remote machine that manages many vaults for several machines, with sign-in, encryption, and permissions for each client, such as read-only access.
