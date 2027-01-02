from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .eval_data import (
    GRADES,
    HELPFUL,
    EvalError,
    append_jsonl,
    graded,
    pair_key,
    pair_label,
    prompts_before,
    quote,
    read_jsonl,
)

KEYS = "keys: Enter accepts, 1 essential, 2 useful, 3 neutral, 4 distracting, u goes back, q quits"
BACK = "u"
QUIT = "q"


def grade_pairs(folder: Path, read: Callable[[str], str] = input, show: Callable[[str], None] = print) -> int:
    if not (folder / "suggestions.jsonl").is_file():
        raise EvalError("grading pairs: no suggestions.jsonl; run anchorhold eval suggest")
    prompts = read_jsonl(folder / "prompts.jsonl")
    by_id = {prompt["id"]: prompt for prompt in prompts}
    order = _in_order(folder, prompts)
    suggestions = {pair_key(row): row for row in read_jsonl(folder / "suggestions.jsonl")}
    grades = graded(folder)
    place = _next_ungraded(order, grades, 0)
    done: set[tuple[str, str, str, str]] = set()
    history: list[int] = []
    while place < len(order):
        pair = order[place]
        key = pair_key(pair)
        prompt = by_id[pair["prompt_id"]]
        default = grades.get(key) or suggestions.get(key)
        show(screen(pair, prompt, prompts_before(prompts, prompt), default, place + 1, len(order)))
        grade = _ask_grade(read, show, default)
        if grade == QUIT:
            break
        if grade == BACK:
            if history:
                place = history.pop()
            elif place > 0:
                place -= 1
            else:
                show("nothing to go back to")
            continue
        enough = _ask_enough(read, show, pair, grade, default)
        if enough == QUIT:
            break
        row = {
            "prompt_id": pair["prompt_id"],
            "vault": pair["vault"],
            "path": pair["path"],
            "heading": pair["heading"],
            "grade": grade,
            "excerpt_enough": enough,
            "graded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        append_jsonl(folder / "grades.jsonl", [row])
        grades[key] = row
        done.add(key)
        history.append(place)
        place = _next_ungraded(order, grades, place + 1)
    return len(done)


def remaining(folder: Path) -> int:
    grades = graded(folder)
    return sum(1 for pair in _in_order(folder, read_jsonl(folder / "prompts.jsonl")) if pair_key(pair) not in grades)


def screen(pair: dict, prompt: dict, before: list[dict], suggestion: dict | None, place: int, total: int) -> str:
    lines = [f"pair {place} of {total}", f"cwd: {prompt.get('cwd') or 'unknown'}"]
    if before:
        lines.append("before:")
        lines += [quote(earlier["prompt"]) for earlier in before]
    lines += ["prompt:", quote(prompt["prompt"]), "", f"section: {pair_label(pair)}"]
    text, cut = pair["text"], pair["excerpt_chars"]
    lines.append(f"{text[:cut]}\n--- excerpt cut here ---\n{text[cut:]}" if cut < len(text) else text)
    lines.append("")
    if suggestion is None:
        lines.append("suggested: none")
    else:
        label = "your grade" if "graded_at" in suggestion else "suggested"
        enough = suggestion.get("excerpt_enough")
        note = "" if enough is None else f" (excerpt holds the needed fact: {'yes' if enough else 'no'})"
        lines.append(f"{label}: {suggestion['grade']}{note}")
    lines.append(KEYS)
    return "\n".join(lines)


def _ask_grade(read: Callable[[str], str], show: Callable[[str], None], default: dict | None) -> str:
    while True:
        answer = _read(read, "grade: ")
        if answer in (QUIT, BACK):
            return answer
        if answer == "" and default is not None:
            return default["grade"]
        if answer in ("1", "2", "3", "4"):
            return GRADES[int(answer) - 1]
        show("no suggestion; type 1-4, u or q" if answer == "" else "type Enter, 1-4, u or q")


def _ask_enough(
    read: Callable[[str], str],
    show: Callable[[str], None],
    pair: dict,
    grade: str,
    default: dict | None,
) -> bool | str | None:
    if grade not in HELPFUL:
        return None
    if pair["excerpt_chars"] >= len(pair["text"]):
        return True
    suggested = default.get("excerpt_enough") if default and default.get("grade") in HELPFUL else None
    hint = "" if suggested is None else f"Enter = {'y' if suggested else 'n'}, "
    while True:
        answer = _read(read, f"excerpt holds the needed fact? [{hint}y, n] ")
        if answer == QUIT:
            return QUIT
        if answer == "" and suggested is not None:
            return suggested
        if answer in ("y", "n"):
            return answer == "y"
        show("type y or n" if suggested is None else "type Enter, y or n")


def _read(read: Callable[[str], str], prompt: str) -> str:
    try:
        return read(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return QUIT


def _next_ungraded(order: list[dict], grades: dict, start: int) -> int:
    return next((n for n in range(start, len(order)) if pair_key(order[n]) not in grades), len(order))


def _in_order(folder: Path, prompts: list[dict]) -> list[dict]:
    pool = read_jsonl(folder / "pool.jsonl")
    if (folder / "grades.frozen").exists():
        pool = [pair for pair in pool if pair["from"] == "run"]
    sessions: dict[str, int] = {}
    places: dict[str, tuple[int, int]] = {}
    for prompt in prompts:
        sessions.setdefault(prompt["session_id"], len(sessions))
        places[prompt["id"]] = (sessions[prompt["session_id"]], prompt["turn"])
    indexed = sorted(enumerate(pool), key=lambda item: (*places.get(item[1]["prompt_id"], (len(sessions), 0)), item[0]))
    return [pair for _, pair in indexed]
