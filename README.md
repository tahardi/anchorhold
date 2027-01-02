# Anchorhold

Index one or more Obsidian vaults into a single SQLite database — FTS5 keyword search plus
local semantic embeddings — so coding agents (Claude Code, etc.) can find relevant
notes in milliseconds instead of grepping thousands of files.

Inspired by [claude-mem](https://github.com/thedotmack/claude-mem)'s architecture
(FTS5 + local MiniLM vectors, token-conscious search→get funnel), but built for
files: heading-level chunking, incremental re-index on mtime/hash, and deletes
that actually prune the index.

- **Several vaults**: each folder in the config is a vault. Search covers them all, and notes are
  saved to the first one you have not marked as shared.
- **Markdown, Quarto, and R Markdown**: `.md`, `.qmd`, and `.Rmd` files are indexed.
- **Hybrid search**: BM25 keyword + `all-MiniLM-L6-v2` vector KNN (384-dim, ONNX,
  fully local — no API calls), merged with reciprocal rank fusion.
- **One DB file**: notes, chunks, FTS index, and vectors all live in
  `~/.local/state/anchorhold/index.db`.
- **Incremental**: unchanged notes are skipped by mtime+size; edits re-index just
  that note; deleted/renamed files are pruned.
- **CLI and Claude Code plugin, same core**: the `anchorhold` command, and a plugin whose
  server gives Claude search, read, and save tools, adds relevant notes to your prompts
  automatically, and re-indexes your vaults as they change.

## Setup

Requires Python ≥3.11 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/tahardi/anchorhold.git anchorhold   # clone anywhere; later steps run from this folder
cd anchorhold
uv tool install . -c constraints.txt
```

This installs two commands, `anchorhold` and `anchorhold-mcp`, into `~/.local/bin`. If your shell
cannot find them, run `uv tool update-shell` and open a new terminal. Install from the main clone,
never from a git worktree: see [Development](#development).

Configure your vault location:

```bash
mkdir -p ~/.config/anchorhold
cp config.example.yaml ~/.config/anchorhold/config.yaml
$EDITOR ~/.config/anchorhold/config.yaml   # set each vault path
```

List each folder under `vaults` with a unique `name` (lowercase letters, digits, and
hyphens) and a `path`. Mark a folder you share with someone with `shared: true`; notes are saved
to the first folder that is not shared. Add `recall: false` to keep a vault out of
[automatic recall](#automatic-recall) while it stays searchable. Delete the second entry if you
have only one folder. `index.exclude` lists folder names that are never indexed or written to
(`.obsidian`, `.trash`, `.git`, and `.smart-env` by default), and `search.default_limit` is how many
results a search returns when `-n` is not given (8 by default). An older `config.toml` still works
until the first `anchorhold config set`, which writes `config.yaml` and renames the old file to
`config.toml.bak`.

The index lives at `~/.local/state/anchorhold/index.db` unless `db` names another file, which must
sit outside every vault. `ANCHORHOLD_DB` overrides `db`. `ANCHORHOLD_VAULT` replaces the vault list
with one private vault and, unless `ANCHORHOLD_DB` is set, gives it its own index,
`~/.local/state/anchorhold/env-index.db`.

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

## Claude Code plugin

The plugin is the one way to set up Claude Code, on Linux and Windows alike. Run these from any
folder:

```bash
claude plugin marketplace add tahardi/anchorhold
claude plugin install anchorhold@anchorhold
```

Restart Claude Code. The plugin starts the `anchorhold-mcp` command installed in Setup, so install
that first, and it adds the hooks that make [automatic recall](#automatic-recall) work. The server
brings its own instructions, which Claude reads at session start, so no skill needs linking.

If you set anchorhold up before the plugin existed, remove the old standalone server. Check with:

```bash
claude mcp list
```

If it lists a server named `anchorhold` (not `plugin:anchorhold:anchorhold`), remove it:

```bash
claude mcp remove anchorhold --scope user
```

With both in place, two servers run against one index. If they are different versions, each
rebuilds the index when it connects (see [Upgrading](#upgrading)), and both watch your vaults.

The server's tools:

- `anchorhold_search`: ranked snippets from every vault, or one, in `hybrid`, `keyword`, or
  `semantic` mode.
- `anchorhold_get_note`: one note, or one section of it, in parts when it is long.
- `anchorhold_write_note`: create, overwrite, or append to a note, with the same guard rails as
  `anchorhold write`.
- `anchorhold_status`: index freshness, warnings, and each vault's settings and counts.
- `anchorhold_recall`, `anchorhold_recall_agent`, and `anchorhold_recall_reset`: called by the
  plugin's hooks for automatic recall. Claude does not call them.

To let Claude run the CLI without permission prompts, add it to `~/.claude/settings.json`
under `permissions.allow`: `"Bash(anchorhold *)"`.

### Without the plugin

Another MCP client, or Claude Code without the plugin, can run the server directly. You get the
tools but no automatic recall, because the hooks come with the plugin. Never do this next to the
plugin.

```bash
claude mcp add --scope user anchorhold -- anchorhold-mcp
```

On Windows:

```powershell
claude mcp add --scope user anchorhold -- $HOME\.local\bin\anchorhold-mcp.exe
```

## Automatic recall

With the plugin installed, each prompt you send is matched against your notes, and the closest
note sections are added to it as context, headed `[vault:path > heading]`. The same happens to the
task Claude gives a helper agent, matched by the task, its description, and its first sentence. A
line names what was added, with the vault first when more than one vault takes part in recall:

```text
anchorhold: added personal:notes/docker.md > Volumes
anchorhold: added to agent (general-purpose) personal:notes/docker.md > Volumes
```

Recall waits at most 4 seconds for the embedding model. Prompts sent while it is still loading, or
before its first download, add nothing.

- At most 3 sections are added per prompt, and only those whose similarity is at least
  `recall.min_similarity`.
- A slash command's name is dropped, only the first 1,000 characters are matched, and prompts
  under 3 words add nothing.
- A section is added to your prompts once per session; `/clear` and `/compact` start over. Each
  helper agent's task is matched on its own, so it can get a section your prompts already had.
- Vaults marked `recall: false` are never matched, but stay searchable.

Settings, under `recall` in `config.yaml`:

| Setting          | Default | Effect                                                   |
|------------------|---------|----------------------------------------------------------|
| `enabled`        | `true`  | `false` turns automatic recall off.                      |
| `min_similarity` | `0.45`  | From 0 to 1; higher adds fewer, closer notes.            |
| `notice`         | `true`  | `false` hides the line that names each added note.       |
| `agents`         | `true`  | `false` stops adding notes to helper agents' tasks.      |

[docs/recall-threshold.md](docs/recall-threshold.md) explains how the default was chosen.

Anchorhold logs to `~/.local/state/anchorhold/recall-YYYY-MM-DD.jsonl`, one JSON line per event. Every line
has `kind`, `time`, and `session_id`. There are three kinds:

- `recall`: one line for every automatic-read call, including calls that added nothing. It has `agent` (null
  for a typed prompt), `outcome` (`added`, `nothing`, `short`, `not_ready`, or `disabled`), `query_words`
  (words in the prompt query, 0 when it was too short), `ms` (time the call took), `settings`
  (`min_similarity`, `model`, `version`, and the `vaults` with recall on), and `candidates`: the top 10
  sections by similarity, each with `vault`, `path`, `heading`, `similarity`, `search` (what was matched:
  `prompt`, `description`, or `first_sentence`), and `outcome` (`added`, `below_cutoff`, `seen` when it was
  added earlier in the session, or `over_limit` when three better sections were added). `added_chars` is the
  length of the added text, and `cut` has one entry per added section, true when it was shortened.
- `search`: one line for every `anchorhold_search` call, with `query`, `mode`, `vault`, and `results` (the
  `vault`, `path`, and `heading` of each hit).
- `get_note`: one line for every note read with `anchorhold_get_note`, with `vault`, `path`, `heading`, and
  `part`.

No prompt text is logged; `time` and `session_id` find the prompt in Claude Code's own session files. Search
queries are logged because Claude writes them. Searches and note reads carry the session id of the last hook
call the server received. Logs older than 30 days are deleted when the server starts.

## Usage

```bash
anchorhold search "gke node upgrade churn"        # hybrid (default)
anchorhold search "PROB-6165" --keyword           # exact identifiers, fastest
anchorhold search "how do I feel about X" --semantic
anchorhold search "docker" --tag infra -n 5 --json
anchorhold search "docker" --chunks               # every matching section, not the best one per note
anchorhold search "trip ideas" --vault shared     # only one vault
anchorhold get projects/docker-setup.md --heading Volumes
anchorhold get ideas.md --vault shared            # pick a vault when a path is in several
anchorhold index                                  # incremental re-index
anchorhold index --full                           # drop and rebuild the whole index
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

Only one index run works at a time. A second `anchorhold index` prints
`waiting for another index run` and starts when the first one finishes.

## Keeping the index fresh

While Claude Code is open, the plugin's server watches your vaults and re-indexes a changed note
within a few seconds. It also checks every vault in full every 15 minutes. When several Claude
Code windows are open, one server watches and the rest wait. `anchorhold status` reports whether a
server is watching.

When Claude Code is closed, nothing watches, so schedule `anchorhold index` as well: cron on Linux,
below, or Task Scheduler on [Windows](#windows).

```cron
*/15 * * * * /usr/bin/flock -n $HOME/.local/state/anchorhold/index.lock $HOME/.local/bin/anchorhold index --quiet >> $HOME/.local/state/anchorhold/cron.log 2>&1
```

(Write `$HOME` out as an absolute path — cron's environment is minimal.)
`flock -n` skips a run while the previous one is still going. The log self-truncates at 1MB. If the
embedding model isn't available, indexing degrades gracefully to keyword-only and logs a warning.
The next index run embeds whatever was missed once the model is available.

## Upgrading

The plugin runs the `anchorhold-mcp` installed on your machine, not code inside the plugin, so an
upgrade has three parts: pull the code, reinstall the tool, and update the plugin.

Close Claude Code before you upgrade, because its anchorhold server also watches
your vaults. Then, from your clone:

```bash
git pull
uv tool install . -c constraints.txt --reinstall-package anchorhold
claude plugin marketplace update anchorhold
claude plugin update anchorhold@anchorhold
anchorhold index
```

`--reinstall-package anchorhold` is needed because uv otherwise keeps the installed copy when the
version number has not changed.

Some releases change how notes are read. The first time a newer anchorhold opens an index built
by an older one, it deletes the index and builds it again. Your vault is not touched.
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
cd $HOME\code\anchorhold
uv tool install . -c constraints.txt

New-Item -ItemType Directory -Force $HOME\.config\anchorhold | Out-Null
Copy-Item config.example.yaml $HOME\.config\anchorhold\config.yaml
```

To upgrade, run the commands in [Upgrading](#upgrading) from `$HOME\code\anchorhold`. The plugin
commands are the same on Windows.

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

To try your changes in Claude Code, install the tool from your clone as editable, so the installed
commands run the code in that folder:

```bash
uv tool install --editable . -c constraints.txt
```

Never install from a git worktree. The installed commands point at that folder, so they break as
soon as the worktree is deleted. Go back to a normal install with
`uv tool install . -c constraints.txt --reinstall-package anchorhold` from the main clone.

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

Layout: the code is in `src/anchorhold/`, the tests in `tests/`, and the plugin in `plugin/`, listed
by `.claude-plugin/marketplace.json`. Vectors are optional at runtime — if `sqlite-vec` can't load,
everything except semantic search still works.

### Measuring automatic read

The `anchorhold eval` commands build a test set from real prompts, so changes to automatic read can
be measured on real work. Everything they write goes in one folder outside the repo, by default
`~/.local/share/anchorhold-eval/`; pass `--folder PATH` to any of them to use another. On Linux and
macOS a new folder is created readable only by you, and a run warns when an existing folder is not.
Never commit that folder: it holds copies of your notes and your prompts.

```bash
uv run anchorhold eval freeze
uv run anchorhold eval collect --since 2026-12-01 --until 2026-12-28 --prompts 300
uv run anchorhold eval pool
uv run anchorhold eval suggest
uv run anchorhold eval grade
uv run anchorhold eval split
```

- `freeze` copies each configured vault to `vaults/<name>/`, leaving out the `index.exclude`
  folders, writes `config.yaml` pointing at the copy, and indexes it into `index.db`.
- `collect` reads Claude Code's session files under `~/.claude/projects` (or `--projects DIR`) and
  appends whole sessions, in a fixed random order (`--seed N`), until the folder holds at least
  `--prompts` prompts. A later run with a larger `--prompts` adds sessions and keeps the earlier
  rows, so collect again before Claude Code deletes old session files. It skips a session whose
  file changed in the last 6 hours, since it may still be open; a later run picks it up.
- `pool` lists up to 12 candidate sections for each new prompt: the 8 closest by similarity, the 4
  best by keyword, and any section the session searched for or opened by hand.
- `suggest` asks Claude (Sonnet, through `claude -p` on your Claude Code login) for a grade for each
  pair that has none yet, 5 prompts per call (`--batch N`), and prints the cost so far after each
  call. On a Claude subscription that cost is what the calls would cost at API prices, not a
  charge; the calls count toward your usage limits instead. The call loads no settings, plugins,
  tools, or MCP servers and saves no session file. Answers are saved as they arrive, so a rerun
  only asks about pairs still missing.
- `grade` shows each ungraded pair with its prompt, the two prompts before it, the section, and
  Claude's suggestion. Enter accepts it, `1` to `4` pick essential, useful, neutral, or distracting,
  `u` goes back one pair, and `q` quits. For a helpful section whose excerpt is cut, it also asks
  whether the excerpt holds the needed fact. Each answer is saved at once, and the next run starts
  at the first ungraded pair.
- After `split`, `suggest` and `grade` still work, but only on sections a test run added.
- `split` refuses until every pair is graded, then freezes the grades and splits the sessions one
  third to tune and two thirds to score.

Files in the folder, one JSON object per line:

- `prompts.jsonl`: `id` (`<session_id>:<turn>`), `session_id`, `turn`, `kind`, `cwd`, `prompt`,
  `agent`, `description`, `after_compact`.
- `possible_misses.jsonl`: `session_id`, `turn`, `tool` (`search` or `get_note`), `vault`, `path`,
  `heading`.
- `pool.jsonl`: `prompt_id`, `vault`, `path`, `heading`, `text`, `from` (`similarity`, `keyword`,
  `both`, `miss` or `run`), `excerpt_chars`.
- `suggestions.jsonl`: `prompt_id`, `vault`, `path`, `heading`, `grade`, `excerpt_enough`.
  `suggest` also fills in a missing `kind` in `prompts.jsonl`.
- `grades.jsonl`: the same fields as `suggestions.jsonl` plus `graded_at`; a pair graded twice
  keeps its last line.
- `grades.frozen` and `split.json` (`{"seed", "tune", "score"}`), written by `split`.

#### Running the test

`anchorhold eval run` replays the prompts of one set through automatic read, one session at a time
and in turn order, as the plugin would, then scores what it added against the grades.

```bash
uv run anchorhold eval run --name baseline
uv run anchorhold eval run --name stricter --settings stricter.yaml --set tune
```

It prints the helpful-hit rate (prompts with a helpful grade that got a helpful section), the noise
rate (prompts that got a neutral or distracting section), the distracting rate, precision, wasted
tokens per prompt, how often a shortened excerpt was still enough, the sections added in more than
10% of sessions, and every added section that has no grade yet. Those ungraded sections are also
appended to `pool.jsonl` with `from: run`, so they can be graded. `--set` picks `tune` or `score`
(the default). A run never writes to the recall log.

`--settings` names a YAML file of recall settings laid over the frozen `config.yaml`. Only settings
under `recall:` can change, and each is checked as in `config.yaml`:

```yaml
recall:
  min_similarity: 0.5
  agents: false
```

Each run is saved as `results/<name>.json` in the eval folder, replacing any earlier run of that
name. It records the git commit and whether the checkout had changes, the settings given and the
settings in effect, the model, every prompt's outcome, time and added sections, and the scores. It
holds note text and paths, so it stays in the private eval folder and is never committed.

#### Hard limits

Every run also checks automatic read's hard limits, saves each as pass or fail under `limits`, and
prints one line per limit:

- Speed: over the prompts that reached the model, the 95th percentile call takes at most 1,500 ms
  and the slowest at most 3,000 ms. The plugin's hook gives up after 5 s. The first call, which
  loads the model, is reported but not counted.
- Tokens: at most 3 sections and 600 tokens (4 characters each) added to one prompt.
- Recall off: nothing is added from a vault with `recall: false`.
- xena-vm: every added section from a note tagged `xena-vm` shows its tags.
- Repeats: no section is added twice in one session, except after the session is compacted.
  Agents start fresh.

`anchorhold eval limits` checks the same limits, plus freshness, without any private data. It
copies the repo's public test vault into a temporary folder, adds a recall-off copy of it and
6,000 made-up sections (`--filler N`), indexes them with the real model, and replays 31 public
prompts as `--rounds` sessions (default 3). Freshness means a note saved through anchorhold is
found on the next prompt, and a new note written on disk is found within 60 seconds while the
index watches the vault. Its xena-vm check also fails when no tagged section was added, so a
setup that stops reaching the tagged test note fails instead of passing with nothing checked.
`--settings` takes the same file as `eval run`. It exits 0 only when every limit passes.

It needs only a clone of the repo, so it runs the same on Windows:

```bash
uv run --frozen anchorhold eval limits
```
