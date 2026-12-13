# anchorhold

An *anchorhold* is the vaulted cell an anchorite lives in — a fitting name at
Anchorage for a tool whose whole job is fast access to an Obsidian vault.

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
git clone <this-repo> ~/Documents/code/python/anchorhold   # anywhere works
uv tool install --editable ~/Documents/code/python/anchorhold -c ~/Documents/code/python/anchorhold/constraints.txt
```

Configure your vault location:

```bash
mkdir -p ~/.config/anchorhold
cp ~/Documents/code/python/anchorhold/config.example.toml ~/.config/anchorhold/config.toml
$EDITOR ~/.config/anchorhold/config.toml   # set vault = "..."
```

First index (downloads the ~90MB embedding model once, from Hugging Face):

```bash
anchorhold index
anchorhold status
```

## Usage

```bash
anchorhold search "gke node upgrade churn"        # hybrid (default)
anchorhold search "PROB-6165" --keyword           # exact identifiers, fastest
anchorhold search "how do I feel about X" --semantic
anchorhold search "docker" --tag infra -n 5 --json
anchorhold get projects/docker-setup.md --heading Volumes
anchorhold index                                  # incremental re-index
anchorhold write inbox/idea.md --content "# Idea" # create a note, reindex
echo "- follow up" | anchorhold write TODO.md --append
```

Search returns compact ranked snippets with token estimates; use `get` to pull
full text. `--keyword` never loads the embedding model (<300ms).

`write` is guard-railed: only `.md` files, only inside the vault (absolute
paths, `..`, symlink escapes, hidden and excluded dirs are rejected — if the
indexer wouldn't see it, the write is refused). Default mode fails if the note
exists; pass `--overwrite` or `--append` explicitly.

## Keeping the index fresh (cron)

```cron
*/15 * * * * /usr/bin/flock -n $HOME/.local/state/anchorhold/index.lock $HOME/.local/bin/anchorhold index --quiet >> $HOME/.local/state/anchorhold/cron.log 2>&1
```

(Write `$HOME` out as an absolute path — cron's environment is minimal.)
The log self-truncates at 1MB. If the embedding model isn't available, indexing
degrades gracefully to keyword-only and logs a warning.

## Windows

Everything above works on Windows (PowerShell) with these differences. Paths below
assume the repo is cloned to `$HOME\code\anchorhold`.

```powershell
uv tool install --editable $HOME\code\anchorhold -c $HOME\code\anchorhold\constraints.txt

New-Item -ItemType Directory -Force $HOME\.config\anchorhold | Out-Null
Copy-Item $HOME\code\anchorhold\config.example.toml $HOME\.config\anchorhold\config.toml
```

In `config.toml`, write the vault path with forward slashes or a single-quoted string.
Backslashes inside a double-quoted TOML string are escape characters.

```toml
vault = "C:/Users/you/obsidian/MyVault"
```

**Keep the index fresh** (replaces cron). This registers a Task Scheduler task named
`anchorhold-index` that runs `anchorhold index --quiet` every 15 minutes and appends to
`%USERPROFILE%\.local\state\anchorhold\cron.log`. A run is skipped if the previous one
is still going. The task runs only while you are logged in.

```powershell
.\scripts\windows\register-index-task.ps1
.\scripts\windows\register-index-task.ps1 -IntervalMinutes 30
Unregister-ScheduledTask -TaskName anchorhold-index -Confirm:$false
```

**MCP server:**

```powershell
claude mcp add --scope user anchorhold -- $HOME\.local\bin\anchorhold-mcp.exe
```

**Skill** (a junction, so no admin rights or Developer Mode needed):

```powershell
New-Item -ItemType Junction `
    -Path $HOME\.claude\skills\obsidian-notes `
    -Target $HOME\code\anchorhold\skill\obsidian-notes
```

## Claude Code integration

**MCP server** (structured tools: `anchorhold_search`, `anchorhold_get_note`,
`anchorhold_write_note`, `anchorhold_status`):

```bash
claude mcp add --scope user anchorhold -- uv run --project ~/Documents/code/python/anchorhold anchorhold-mcp
```

**Skill + CLI** (teaches Claude to reach for `anchorhold search` when you mention your notes):

```bash
ln -s ~/Documents/code/python/anchorhold/skill/obsidian-notes ~/.claude/skills/obsidian-notes
```

Then allow the CLI without permission prompts by adding to `~/.claude/settings.json`
under `permissions.allow`: `"Bash(anchorhold *)"`.

## Corporate PyPI firewalls

`[tool.uv] constraint-dependencies` in `pyproject.toml` (mirrored in
`constraints.txt` for `uv tool install -c`) caps a few transitive deps whose
newest artifacts are quarantined by Socket-style package firewalls. The caps
are harmless on the open internet; bump them freely if you're not behind one.

## Development

```bash
uv run pytest            # offline, fast (FakeEmbedder)
uv run pytest -m slow    # real-model smoke test
```

Layout: `src/anchorhold/{config,vault,chunker,db,embedder,indexer,search,cli,mcp_server}.py`.
Vectors are optional at runtime — if `sqlite-vec` can't load, everything except
semantic search still works.
