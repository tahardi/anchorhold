"""Notes, prompts, and scoring shared by the automatic read experiments."""

from __future__ import annotations

import random
import re
import sqlite3
import tomllib
from pathlib import Path

import numpy as np

from anchorhold.chunker import chunk

HERE = Path(__file__).parent
TESTS = HERE.parents[1] / "tests"
WORK = HERE / "work"
MODELS = WORK / "models"
SCORES = WORK / "scores"
FILLER = WORK / "til"
FILLER_SECTIONS = 2_000
MINILM = "sentence-transformers/all-MiniLM-L6-v2"
MAX_ADDED = 3


def load_sections(root: Path) -> list[tuple[str, str]]:
    found = []
    for file in sorted(root.rglob("*.md")):
        if file.name.lower() in ("readme.md", "contributing.md"):
            continue
        text = file.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r"^# (.*)", text, re.M)
        title = match.group(1) if match else file.stem
        for c in chunk(text):
            if c.text.strip():
                found.append((file.relative_to(root).as_posix(), f"{title} > {c.heading_path}\n{c.text}"))
    return found


def load_filler() -> list[tuple[str, str]]:
    sections = load_sections(FILLER)
    random.Random(0).shuffle(sections)
    return sections[:FILLER_SECTIONS]


def _cases() -> list[tuple[str, set[str], bool]]:
    cases = []
    for path, harder in ((TESTS / "recall_cases.toml", False), (HERE / "cases.toml", True)):
        for case in tomllib.loads(path.read_text(encoding="utf-8"))["cases"]:
            right = set(case.get("notes", [])) | ({case["note"]} if "note" in case else set())
            cases.append((case["prompt"], right, harder))
    return cases


BASE = load_sections(TESTS / "recall_vault") + load_sections(HERE / "notes")
CASES = _cases()
PROMPTS = [prompt for prompt, _, _ in CASES]
RIGHT = [right for _, right, _ in CASES]
HARDER = np.array([harder for _, _, harder in CASES])
RELATED = np.array([bool(right) for right in RIGHT])
EVERY = np.ones(len(CASES), bool)


def unit(rows: list) -> np.ndarray:
    a = np.array(rows)
    return a / np.linalg.norm(a, axis=1, keepdims=True)


def score_file(name: str) -> Path:
    return SCORES / (name.replace("/", "_") + ".npy")


def keyword_scores(texts: list[str]) -> np.ndarray:
    """BM25 with the same OR query as anchorhold, but one column instead of four weighted ones."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE f USING fts5(t, tokenize='porter unicode61')")
    conn.executemany("INSERT INTO f(rowid, t) VALUES(?, ?)", list(enumerate(texts)))
    scores = np.zeros((len(PROMPTS), len(texts)))
    for i, prompt in enumerate(PROMPTS):
        query = " OR ".join(f'"{t}"' for t in re.findall(r"[\w/-]+", prompt))
        for row, score in conn.execute("SELECT rowid, bm25(f) FROM f WHERE f MATCH ?", (query,)):
            scores[i, row] = -score
    return scores


def evaluate(scores: np.ndarray, paths: list[str], cutoff: float, which: np.ndarray = EVERY) -> tuple[int, ...]:
    """Prompts given a right note, false matches, sections from a right note, sections added."""
    hits = false = right = added = 0
    for i in np.where(which)[0]:
        top = [paths[j] for j in np.argsort(-scores[i])[:MAX_ADDED] if scores[i, j] >= cutoff]
        added += len(top)
        if not RELATED[i]:
            false += bool(top)
            continue
        good = sum(path in RIGHT[i] for path in top)
        hits += good > 0
        right += good
    return hits, false, right, added


def best_cutoff(scores: np.ndarray, paths: list[str], max_false: int) -> str:
    tried = [(*evaluate(scores, paths, cutoff), cutoff) for cutoff in np.unique(scores.max(1))]
    hits, _, right, added, cutoff = max((t for t in tried if t[1] <= max_false), key=lambda t: t[0])
    return f"{hits}/{RELATED.sum()} (cutoff {cutoff:.2f}, right/added {right}/{added})"


def ranked_first(scores: np.ndarray, paths: list[str]) -> int:
    return sum(paths[scores[i].argmax()] in RIGHT[i] for i in np.where(RELATED)[0])
