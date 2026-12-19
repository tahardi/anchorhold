---
name: obsidian-notes
description: Search and write the user's personal Obsidian notes. Use whenever the user references their notes, vault, or past writing — "my notes", "did I write about", "check my obsidian", "what do my notes say" — or asks to save something to their notes ("note this down", "add to my vault", "write a note"). Also use when personal context (projects, decisions, journal, recipes, contacts) would answer a question better than the codebase or web. Backed by a local hybrid (keyword+semantic) index; never grep, glob, or Write the vault directly.
---

# The user's Obsidian notes

The vault is indexed into SQLite (FTS5 + local embeddings) by `anchorhold`.
Search returns compact ranked snippets with token estimates — cheap to call,
so search first and fetch full text only for hits that matter.

## Commands

```bash
anchorhold search "QUERY"                 # hybrid keyword+semantic (default)
anchorhold search "QUERY" --keyword       # exact identifiers/names — fastest
anchorhold search "QUERY" --semantic      # conceptual, no keyword overlap needed
anchorhold search "QUERY" --tag TAG -n 5  # filter by note tag, limit results
anchorhold search "QUERY" --json          # structured output
anchorhold search "QUERY" --vault NAME    # only one vault
anchorhold get PATH                       # full note text (vault-relative path)
anchorhold get PATH --heading "Section"   # just one section
anchorhold get PATH --vault NAME          # pick a vault when a path is in several
anchorhold status                         # index freshness / counts
anchorhold write PATH --content "TEXT"    # create a note (rejected if it exists)
anchorhold write PATH --append --content "TEXT"     # append (create if missing)
anchorhold write PATH --overwrite --content "TEXT"  # replace existing
anchorhold write PATH --vault NAME --content "TEXT" # save to a named (e.g. shared) vault
```

An MCP server may also be registered (`anchorhold_search`, `anchorhold_get_note`,
`anchorhold_write_note`, `anchorhold_status` tools) — prefer whichever surface is
available; identical results.

## Rules

- Search BEFORE grepping: never Grep/Glob/Read the vault directory directly —
  the index is faster, cheaper, and semantically aware.
- Write through `anchorhold write` (or `anchorhold_write_note`), never with
  direct file tools — it confines writes to indexable .md files inside the
  vault and reindexes immediately.
- When saving a note, search first: prefer appending to an existing relevant
  note over creating a near-duplicate. Ask the user where it goes if unclear.
- Never `--overwrite` a note you haven't just read; prefer `--append`.
- Result lines are `score vault:path § heading (~tokens, matched_by)` followed by a
  snippet. Use `get` with the path (and `--vault`, `--heading`) to pull full text.
- Leave out `--vault` when saving, so the note goes to the private vault. Name a
  shared vault only when the user asks for it.
- Use `--keyword` when the user gives an exact term (ticket ID, tool name,
  person); default hybrid otherwise; `--semantic` for vibes/conceptual recall.
- A scheduled job (cron on Linux, Task Scheduler on Windows) re-indexes every 15
  minutes; `write` reindexes on the spot. If
  results look stale (note edited seconds ago in the app), run
  `anchorhold index` first — it's incremental and fast.
- If `status` shows `vault_exists: False`, the vault isn't set up on this
  machine; tell the user instead of improvising.
