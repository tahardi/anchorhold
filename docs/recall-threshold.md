# Recall Threshold

Measured on 2026-12-19 with `sentence-transformers/all-MiniLM-L6-v2`, after notes are split into pieces the model reads
in full.

Automatic reading adds a note to a prompt only when one of its pieces has a similarity at or above
`[recall] min_similarity`. The default is **0.45**.

## How It Was Measured

The test set is 27 made-up notes in `tests/recall_vault/` and 30 prompts in `tests/recall_cases.toml`, written and
committed before anything was run. Fifteen prompts should bring up one named note. Fifteen should bring up nothing;
seven of those share a word with a note, such as "bootstrap", "curry", "replication", "chain", "proxy", "crate", and
"exposure", and a few sit near a note's topic, such as a SQL question next to the database note.

For each threshold, the table counts:

- **Unrelated:** prompts that should add nothing but have a piece at or above the threshold. The target is at most 1.
- **Related:** prompts whose right note is among the top three notes and at or above the threshold. The target is at
  least 10.

Run it with:

```bash
uv run --frozen pytest -m slow tests/test_recall_threshold.py -s
```

## Results

| Threshold | Unrelated (max 1) | Related (min 10) | Meets both |
|-----------|-------------------|------------------|------------|
| 0.20      | 10                | 15               |            |
| 0.25      | 8                 | 15               |            |
| 0.30      | 4                 | 15               |            |
| 0.35      | 3                 | 13               |            |
| 0.40      | 1                 | 13               | yes        |
| 0.45      | 0                 | 13               | yes        |
| 0.50      | 0                 | 11               | yes        |
| 0.55      | 0                 | 8                |            |
| 0.60      | 0                 | 5                |            |
| 0.65      | 0                 | 3                |            |
| 0.70      | 0                 | 1                |            |
| 0.75      | 0                 | 1                |            |
| 0.80      | 0                 | 1                |            |

Thresholds 0.40 to 0.50 meet both targets, so the default is the middle, 0.45.

On 2026-12-19 the test was run again with each prompt first passed through the same step automatic reading uses,
which drops a slash command's name and keeps the first 1,000 characters. None of the 30 prompts is a slash command or
that long, so every count above stayed the same.

## What the Misses Look Like

- The right note was always the top note for every related prompt. The threshold alone decides whether it is added.
- The two related prompts that 0.45 misses are both statistics questions: deciding when to stop an A/B test (0.344) and
  a confidence interval for a median with repeated users (0.319). They are phrased as problems and share few words with
  the notes.
- The closest unrelated prompt is "Summarize the changes in the last three commits", which scores 0.433 against the git
  rebase note. It is the one unrelated hit at 0.40, and it is only 0.017 under the default.
- Shared words alone did not cause false matches: the strongest of the seven was "Add a bootstrap script", at 0.380
  against the Python packaging note.

The margin on the unrelated side is small, so a real vault with more notes may add a few more near misses. Anyone who
sees too many unhelpful notes can raise `min_similarity` in the config.
