# anchorhold

An *anchorhold* is the vaulted cell an anchorite lives in — a fitting name for a
tool whose whole job is fast access to an Obsidian vault.

Index an Obsidian vault into a single SQLite database — FTS5 keyword search plus
local semantic embeddings — so coding agents (Claude Code, etc.) can find relevant
notes in milliseconds instead of grepping thousands of markdown files.

Inspired by [claude-mem](https://github.com/thedotmack/claude-mem)'s architecture
(FTS5 + local MiniLM vectors, token-conscious search→get funnel), but built for
files: heading-level chunking, incremental re-index on mtime/hash, and deletes
that actually prune the index.

- **Hybrid search**: BM25 keyword + `all-MiniLM-L6-v2` vector KNN (384-dim, ONNX,
  fully local — no API calls), merged with reciprocal rank fusion.
- **One DB file**: notes, chunks, FTS index, and vectors all live in
  `~/.local/state/anchorhold/index.db`.
- **Incremental**: unchanged notes are skipped by mtime+size; edits re-index just
  that note; deleted/renamed files are pruned.
- **Two interfaces, same core**: a fast CLI and an MCP server.

## Setup

Requires Python ≥3.11 and [uv](https://docs.astral.sh/uv/).

```bash
git clone <this-repo> anchorhold   # clone anywhere; later steps run from this folder
cd anchorhold
uv tool install --editable . -c constraints.txt
```

Configure your vault location:

```bash
mkdir -p ~/.config/anchorhold
cp config.example.yaml ~/.config/anchorhold/config.yaml
$EDITOR ~/.config/anchorhold/config.yaml   # set each vault path
```

List each folder under `vaults` with a unique `name` (lowercase letters, digits, and
hyphens) and a `path`. Mark a folder you share with someone with `shared: true`; notes are saved
to the first folder that is not shared. Delete the second entry if you have only one folder. An
older `config.toml` still works until the first `anchorhold config set`, which writes
`config.yaml` and renames the old file to `config.toml.bak`.

`anchorhold config show` prints every setting, defaults included, as YAML (`--json` for JSON).
`anchorhold config set` reads a JSON object of settings on stdin, checks it, saves it to
`config.yaml` (keeping the previous file as `config.yaml.bak`), and prints whether the index
needs a rebuild. Saving drops comments in the file.

First index (downloads the ~90MB embedding model once, from Hugging Face):

```bash
anchorhold index
anchorhold status
```

The model is kept in `~/.local/state/anchorhold/models`, next to the index, and needs no
network after that first download. Set `FASTEMBED_CACHE_PATH` to keep it somewhere else.

## Usage

```bash
anchorhold search "gke node upgrade churn"        # hybrid (default)
anchorhold search "PROB-6165" --keyword           # exact identifiers, fastest
anchorhold search "how do I feel about X" --semantic
anchorhold search "docker" --tag infra -n 5 --json
anchorhold search "trip ideas" --vault shared     # only one vault
anchorhold get projects/docker-setup.md --heading Volumes
anchorhold get ideas.md --vault shared            # pick a vault when a path is in several
anchorhold index                                  # incremental re-index
anchorhold write inbox/idea.md --content "# Idea" # create a note, reindex
echo "- follow up" | anchorhold write TODO.md --append
anchorhold write plans.md --vault shared --content "# Plans"  # save to a shared vault
anchorhold status                                 # counts and settings per vault, and any warning
anchorhold status --skipped                       # each skipped file and why
```

Indexing skips sync conflict copies (names containing "conflicted copy") and, on Windows, files
the sync tool has not downloaded, and never follows links inside a vault. Status counts each of
these. Temporary Office files (names starting `~$`) are ignored and not counted. On Windows, mark
vault folders as available offline, or their online-only notes stay out of search.

Search returns compact ranked snippets with token estimates; use `get` to pull
full text. `--keyword` never loads the embedding model (<300ms). Search covers
every vault unless `--vault` names one, and each result line starts with
`vault:path`. When a path matches notes in several vaults, `get` lists them and
asks for `--vault`.

`write` is guard-railed: only `.md` files, only inside the vault (absolute
paths, `..`, symlink escapes, hidden and excluded dirs are rejected — if the
indexer wouldn't see it, the write is refused). Default mode fails if the note
exists; pass `--overwrite` or `--append` explicitly. Notes are saved to the
first vault that is not shared; saving to a shared vault requires `--vault`.

## Keeping the index fresh (cron)

```cron
*/15 * * * * /usr/bin/flock -n $HOME/.local/state/anchorhold/index.lock $HOME/.local/bin/anchorhold index --quiet >> $HOME/.local/state/anchorhold/cron.log 2>&1
```

(Write `$HOME` out as an absolute path — cron's environment is minimal.)
The log self-truncates at 1MB. If the embedding model isn't available, indexing
degrades gracefully to keyword-only and logs a warning. The next index run
embeds whatever was missed once the model is available.

## Upgrading

Some releases change how notes are read. The first time a newer anchorhold opens an index built
by an older one, it deletes the index and builds it again. Your vault is not touched.

Close Claude Code before you upgrade, because its anchorhold server also watches
your vault. Then run:

```bash
anchorhold index
```

The first run after a rebuild embeds every note, so it takes about as long as your first index.
Until it finishes, `anchorhold status` shows 0 notes and searches return nothing.

An older anchorhold that opens an index built by a newer one also rebuilds it, because the
index holds one schema version. Do not run two versions against the same index, for example an
installed plugin and a development checkout. Each time the other one connects, it rebuilds the
index and embeds every note again. Upgrade every copy and restart Claude Code before you index.

Rebuilding is deliberate. The index is a copy of your notes, so a rebuild costs only time, and
going back to an older release needs no manual step. Refusing a newer index would stop the
repeated rebuilds, but it would also block a rollback until you delete the index file by hand.

## Windows

Everything above works on Windows (PowerShell) with these differences. Paths below
assume the repo is cloned to `$HOME\code\anchorhold`.

```powershell
uv tool install --editable $HOME\code\anchorhold -c $HOME\code\anchorhold\constraints.txt

New-Item -ItemType Directory -Force $HOME\.config\anchorhold | Out-Null
Copy-Item $HOME\code\anchorhold\config.example.yaml $HOME\.config\anchorhold\config.yaml
```

In `config.yaml`, write each vault path with forward slashes or a single-quoted string.
Backslashes inside a double-quoted YAML string are escape characters.

```yaml
vaults:
  - name: personal
    path: 'C:\Users\you\obsidian\MyVault'
```

**Keep the index fresh** (replaces cron). This registers a Task Scheduler task named
`anchorhold-index` that runs `anchorhold index --quiet --log PATH` every 15 minutes.
`--log` takes a path ending in `.log`. It trims the file when it is over 1 MB and then
appends the output, so the log can be trimmed while the task runs, which `>>` would
prevent. The log is `%USERPROFILE%\.local\state\anchorhold\cron.log`. A run is skipped
if the previous one is still going. The task runs only while you are logged in.

Windows blocks `.ps1` files by default, so run the script like this, which changes no
settings on your machine:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\register-index-task.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\register-index-task.ps1 -IntervalMinutes 30
Unregister-ScheduledTask -TaskName anchorhold-index -Confirm:$false
```

**Non-English text.** `anchorhold` reads piped text as UTF-8, and refuses text that is
not valid UTF-8 instead of saving it garbled. A leading byte order mark (BOM) is ignored,
in piped text, in `config.yaml`, and in notes. Windows PowerShell 5.1 sends piped text as
ASCII, which garbles anything else. For non-English text, use PowerShell 7 or pass
`--content` instead of piping.

**MCP server:**

```powershell
claude mcp add --scope user anchorhold -- $HOME\.local\bin\anchorhold-mcp.exe
```

## Claude Code integration

**MCP server** (structured tools: `anchorhold_search`, `anchorhold_get_note`,
`anchorhold_write_note`, `anchorhold_status`). The server brings its own instructions,
which Claude reads at session start, so no skill needs linking:

```bash
claude mcp add --scope user anchorhold -- uv run --project "$PWD" anchorhold-mcp
```

To let Claude run the CLI without permission prompts, add it to `~/.claude/settings.json`
under `permissions.allow`: `"Bash(anchorhold *)"`.

## Corporate PyPI firewalls

`[tool.uv] constraint-dependencies` in `pyproject.toml` (mirrored in
`constraints.txt` for `uv tool install -c`) caps a few transitive deps whose
newest artifacts are quarantined by Socket-style package firewalls. The caps
are harmless on the open internet; bump them freely if you're not behind one.

## Development

Versions are pinned in `uv.lock`, which covers Linux, Windows, and macOS. Run
`make pre-pr` before opening a PR: it checks formatting and lint with ruff, runs
the tests, and checks the pinned packages for known vulnerabilities. `make` with
no target does the same. Run `make format-fix` to reformat the code and apply
ruff's automatic lint fixes.

### Linux

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
sudo apt install make
```

Open a new terminal so it picks up the new `PATH`, then:

```bash
make sync
make pre-pr
```

### Windows (PowerShell)

```powershell
winget install astral-sh.uv
winget install ezwinports.make
```

Open a new PowerShell window so it picks up the new `PATH`, then:

```powershell
make sync
make pre-pr
```

Real-model smoke test (downloads the embedding model on first run):

```bash
uv run --frozen pytest -m slow
```

Layout: `src/anchorhold/{config,config_file,vault,chunker,db,embedder,indexer,search,cli,mcp_server}.py`.
Vectors are optional at runtime — if `sqlite-vec` can't load, everything except
semantic search still works.
