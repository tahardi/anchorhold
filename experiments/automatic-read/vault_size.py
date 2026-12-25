"""Add filler sections to imitate a bigger vault: vault_size.py EMBEDDING_MODEL"""

import sys

import numpy as np
from common import (
    BASE,
    MINILM,
    MODELS,
    PROMPTS,
    RELATED,
    best_cutoff,
    evaluate,
    load_filler,
    ranked_first,
    score_file,
    unit,
)
from fastembed import TextEmbedding

DEFAULT_CUTOFF = 0.45


def main() -> None:
    name = sys.argv[1]
    filler = load_filler()
    model = TextEmbedding(model_name=name, cache_dir=str(MODELS), threads=4)
    prompts = unit(list(model.embed(PROMPTS)))
    extra = prompts @ unit(list(model.embed([text for _, text in filler], batch_size=32))).T
    base = np.load(score_file(name))
    every_path = [path for path, _ in BASE + filler]

    print(name)
    for size in (0, 200, 500, 1_000, len(filler)):
        scores = np.hstack([base, extra[:, :size]])
        paths = every_path[: scores.shape[1]]
        others = np.sort(scores, axis=1)[:, ::-1][:, 10:60].mean(1, keepdims=True)
        print(f"+{size} sections | ranked first {ranked_first(scores, paths)}")
        if name == MINILM:
            hits, false, right, added = evaluate(scores, paths, DEFAULT_CUTOFF)
            print(f"  at {DEFAULT_CUTOFF}: right {hits}, false {false}, right/added {right}/{added}")
        print(f"  at most 3 false, raw score:      {best_cutoff(scores, paths, 3)}")
        print(f"  at most 3 false, relative score: {best_cutoff(scores - others, paths, 3)}")

    if name == MINILM:
        print(f"\nFalse matches at {DEFAULT_CUTOFF} with every filler section")
        for i in np.where(~RELATED)[0]:
            j = scores[i].argmax()
            if scores[i, j] >= DEFAULT_CUTOFF:
                print(f"{scores[i, j]:.2f} | {paths[j]} | {PROMPTS[i]}")


if __name__ == "__main__":
    main()
