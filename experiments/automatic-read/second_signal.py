"""Re-score an embedding model's top 20, with filler added: second_signal.py EMBEDDING_MODEL bm25|RERANKER"""

import sys
import time

import numpy as np
from common import (
    BASE,
    MODELS,
    PROMPTS,
    best_cutoff,
    keyword_scores,
    load_filler,
    ranked_first,
    score_file,
    unit,
)
from fastembed import TextEmbedding

CANDIDATES = 20


def main() -> None:
    name, second = sys.argv[1:3]
    filler = load_filler()
    model = TextEmbedding(model_name=name, cache_dir=str(MODELS), threads=2)
    prompts = unit(list(model.embed(PROMPTS)))
    extra = prompts @ unit(list(model.embed([text for _, text in filler], batch_size=32))).T
    first = np.hstack([np.load(score_file(name)), extra])
    paths = [path for path, _ in BASE + filler]
    texts = [text for _, text in BASE + filler]
    top = np.argsort(-first, axis=1)[:, :CANDIDATES]

    scores = np.full(first.shape, -1e9)
    took = ""
    if second == "bm25":
        np.put_along_axis(scores, top, np.take_along_axis(keyword_scores(texts), top, axis=1), axis=1)
    else:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        reranker = TextCrossEncoder(model_name=second, cache_dir=str(MODELS), threads=2)
        start = time.time()
        for i, prompt in enumerate(PROMPTS):
            scores[i, top[i]] = list(reranker.rerank(prompt, [texts[j] for j in top[i]]))
        took = f" | {(time.time() - start) / len(PROMPTS) * 1000:.0f} ms per prompt"

    for label, s in ((f"{name} alone", first), (f"{name}, then {second}", scores)):
        print(f"{label} | ranked first {ranked_first(s, paths)}")
        print(f"  at most 3 false: {best_cutoff(s, paths, 3)}")
        print(f"  at most 7 false: {best_cutoff(s, paths, 7)}")
    print(f"done{took}")


if __name__ == "__main__":
    main()
