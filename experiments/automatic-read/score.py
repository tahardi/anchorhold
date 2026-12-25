"""Score every prompt against every base section with one model: score.py embed|rerank MODEL"""

import sys

import numpy as np
from common import BASE, MODELS, PROMPTS, SCORES, score_file, unit

SEARCH_PREFIX = "Represent this sentence for searching relevant passages: "


def prefixes(name: str) -> tuple[str, str]:
    if "nomic" in name:
        return "search_query: ", "search_document: "
    return (SEARCH_PREFIX if "bge" in name or "arctic" in name else ""), ""


def main() -> None:
    kind, name = sys.argv[1:3]
    texts = [text for _, text in BASE]
    if kind == "embed":
        from fastembed import TextEmbedding

        model = TextEmbedding(model_name=name, cache_dir=str(MODELS), threads=2)
        for_prompt, for_note = prefixes(name)
        notes = unit(list(model.embed([for_note + t for t in texts], batch_size=16)))
        scores = unit([next(iter(model.embed([for_prompt + p]))) for p in PROMPTS]) @ notes.T
    else:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        model = TextCrossEncoder(model_name=name, cache_dir=str(MODELS), threads=2)
        scores = np.array([list(model.rerank(p, texts, batch_size=32)) for p in PROMPTS])
    SCORES.mkdir(parents=True, exist_ok=True)
    np.save(score_file(name), scores)
    print(f"{name}: {scores.shape}")


if __name__ == "__main__":
    main()
