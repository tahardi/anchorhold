# Automatic Read Investigation

Why does automatic read add notes that don't fit the prompt? These scripts measure that on 68 prompts: the 30 in
`tests/recall_cases.toml` and 38 harder ones in `cases.toml`. 33 have a right note, and 35 should add nothing.

## Findings

- With only the 36 test notes, the default cutoff of 0.45 works: 24 of 33 right notes added, 1 of 35 false matches.
- With 2,000 sections of public tech notes mixed in, 0.45 gives 19 of 35 false matches.
- No single cutoff fixes that. The table shows right notes added with those 2,000 sections, each approach using its best
  cutoff that allows at most 3 false matches.

| Approach                                         | Right notes added |
|--------------------------------------------------|-------------------|
| MiniLM (current model)                           | 9 of 33           |
| MiniLM, relative score                           | 15 of 33          |
| MiniLM top 20, then `bge-reranker-v2-m3-int8`    | 13 of 33          |
| MiniLM top 20, then BM25 keyword score           | 21 of 33          |
| Granite small                                    | 14 of 33          |
| Granite small, relative score                    | 22 of 33          |

"Relative score" is a section's similarity minus the average of that prompt's 11th to 60th best sections.

## Limits

The sample is small, the notes in `notes/` and prompts in `cases.toml` were written for this test, and each cutoff was
chosen on the same prompts it was scored on. Trust the pattern more than the exact numbers. BM25 here uses one column,
while anchorhold weights title, heading, text, and tags separately. BM25 cutoffs depend on vault size and prompt length,
so they do not carry over to another vault.

## Running It

Run these from this folder. The models take about 2 GB of disk, and everything downloaded goes in `work/`, which git
ignores.

```bash
git clone https://github.com/jbranchaud/til work/til
git -C work/til checkout 44014a89718e853dbd8827da9bc0f8f80f490448

uv run --frozen python score.py embed sentence-transformers/all-MiniLM-L6-v2
uv run --frozen python score.py embed ibm-granite/granite-embedding-small-english-r2
uv run --frozen python compare_models.py

uv run --frozen python vault_size.py sentence-transformers/all-MiniLM-L6-v2
uv run --frozen python vault_size.py ibm-granite/granite-embedding-small-english-r2
uv run --frozen python second_signal.py sentence-transformers/all-MiniLM-L6-v2 bm25
uv run --frozen python second_signal.py sentence-transformers/all-MiniLM-L6-v2 BAAI/bge-reranker-v2-m3-int8
```

`compare_models.py` covers every model that `score.py` has scored. The full comparison also used:

- `embed`: `BAAI/bge-small-en-v1.5`, `BAAI/bge-base-en-v1.5`, `snowflake/snowflake-arctic-embed-s`, and
  `nomic-ai/nomic-embed-text-v1.5-Q`
- `rerank`: `Xenova/ms-marco-MiniLM-L-6-v2`, `jinaai/jina-reranker-v1-turbo-en`, and `BAAI/bge-reranker-v2-m3-int8`

`results/` holds the output from 2026-12-25, run with Python 3.12.8, fastembed 0.10.0, and onnxruntime 1.27.0 on an Apple
silicon Mac. The times in it are rough, because several models ran at once.
