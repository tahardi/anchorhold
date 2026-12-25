"""Compare cutoffs and models on the base notes, from the scores score.py saved."""

import numpy as np
from common import (
    BASE,
    HARDER,
    MINILM,
    PROMPTS,
    RELATED,
    RIGHT,
    SCORES,
    best_cutoff,
    evaluate,
    keyword_scores,
    ranked_first,
    score_file,
)


def main() -> None:
    paths = [path for path, _ in BASE]
    minilm = np.load(score_file(MINILM))
    print(f"{len(set(paths))} notes, {len(paths)} sections\n")
    print("MiniLM cutoff | original: right, false | harder: right, false | right/added")
    for cutoff in (0.25, 0.30, 0.35, 0.40, 0.45, 0.50):
        original = evaluate(minilm, paths, cutoff, ~HARDER)
        harder = evaluate(minilm, paths, cutoff, HARDER)
        _, _, right, added = evaluate(minilm, paths, cutoff)
        print(f"{cutoff:.2f} | {original[0]}, {original[1]} | {harder[0]}, {harder[1]} | {right}/{added}")

    print("\nscorer | ranked first | right note added, at most 3 false matches")
    scorers = {file.stem: np.load(file) for file in sorted(SCORES.glob("*.npy"))}
    scorers["bm25"] = keyword_scores([text for _, text in BASE])
    for name, scores in scorers.items():
        print(f"{name} | {ranked_first(scores, paths)} | {best_cutoff(scores, paths, 3)}")

    print("\nMiniLM on the harder prompts")
    for i in np.where(HARDER)[0]:
        j = minilm[i].argmax()
        verdict = "unrelated" if not RELATED[i] else "right" if paths[j] in RIGHT[i] else "wrong"
        print(f"{minilm[i, j]:.2f} | {verdict} | {paths[j]} | {PROMPTS[i]}")


if __name__ == "__main__":
    main()
