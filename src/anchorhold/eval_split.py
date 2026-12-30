from __future__ import annotations

import json
import os
import random
from pathlib import Path

from .eval_data import HELPFUL, MIN_HELPFUL, EvalError, graded, pair_key, read_jsonl


def split(folder: Path, seed: int = 0, min_helpful: int = MIN_HELPFUL) -> dict:
    if (folder / "grades.frozen").exists():
        raise EvalError("splitting sessions: grades are already frozen")
    pool = read_jsonl(folder / "pool.jsonl")
    grades = graded(folder)
    ungraded = sum(1 for row in pool if pair_key(row) not in grades)
    if ungraded:
        raise EvalError(f"splitting sessions: {ungraded} pairs are not graded yet")
    helpful = {row["prompt_id"] for row in pool if grades[pair_key(row)].get("grade") in HELPFUL}
    if len(helpful) < min_helpful:
        raise EvalError(
            f"splitting sessions: only {len(helpful)} prompts have a helpful section; "
            "collect more sessions and grade them"
        )
    sessions = sorted({row["prompt_id"].rsplit(":", 1)[0] for row in pool})
    random.Random(seed).shuffle(sessions)
    cut = len(sessions) // 3
    result = {"seed": seed, "tune": sessions[:cut], "score": sessions[cut:]}
    path = folder / "split.json"
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="")
    os.replace(temp, path)
    (folder / "grades.frozen").touch()
    return result
