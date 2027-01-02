from __future__ import annotations

from .eval_data import HELPFUL, pair_key

NOISE = {"neutral", "distracting"}
MAGNET_SHARE = 0.10


def score(rows: list[dict], grades: list[dict]) -> dict:
    by_pair = {pair_key(g): g for g in grades}
    ids = {row["id"] for row in rows}
    helpful_ids = {g["prompt_id"] for g in grades if g["prompt_id"] in ids and g.get("grade") in HELPFUL}
    hits = noisy = distracting = added = helpful_added = enough = 0
    wasted = 0
    for row in rows:
        kinds = []
        for entry in row["added"]:
            grade = by_pair.get(_key(row, entry), {})
            kinds.append(grade.get("grade"))
            added += 1
            if grade.get("grade") in HELPFUL:
                helpful_added += 1
                enough += not entry["cut"] or grade.get("excerpt_enough") is True
            elif grade.get("grade") in NOISE:
                wasted += entry["chars"] // 4
        hits += row["id"] in helpful_ids and any(k in HELPFUL for k in kinds)
        noisy += any(k in NOISE for k in kinds)
        distracting += "distracting" in kinds
    prompts = len(rows)
    return {
        "prompts": prompts,
        "helpful_prompts": len(helpful_ids),
        "hits": hits,
        "helpful_hit_rate": _rate(hits, len(helpful_ids)),
        "noisy_prompts": noisy,
        "noise_rate": _rate(noisy, prompts),
        "distracting_prompts": distracting,
        "distracting_rate": _rate(distracting, prompts),
        "added": added,
        "helpful_added": helpful_added,
        "precision": _rate(helpful_added, added),
        "wasted_tokens": round(wasted / prompts, 1) if prompts else 0.0,
        "excerpt_enough_count": enough,
        "excerpt_enough": _rate(enough, helpful_added),
    }


def magnets(rows: list[dict], share: float = MAGNET_SHARE) -> list[dict]:
    sessions = {row["session_id"] for row in rows}
    seen: dict[tuple[str, str, str], set[str]] = {}
    for row in rows:
        for entry in row["added"]:
            seen.setdefault((entry["vault"], entry["path"], entry["heading"]), set()).add(row["session_id"])
    found = [
        {
            "vault": vault,
            "path": path,
            "heading": heading,
            "sessions": len(hit),
            "share": _rate(len(hit), len(sessions)),
        }
        for (vault, path, heading), hit in seen.items()
        if len(hit) > share * len(sessions)
    ]
    return sorted(found, key=lambda m: m["sessions"], reverse=True)


def ungraded(rows: list[dict], grades: list[dict]) -> list[dict]:
    known = {pair_key(g) for g in grades}
    return [
        {
            "prompt_id": row["id"],
            "vault": entry["vault"],
            "path": entry["path"],
            "heading": entry["heading"],
            "text": entry["text"],
            "tags": entry["tags"],
        }
        for row in rows
        for entry in row["added"]
        if _key(row, entry) not in known
    ]


def _key(row: dict, entry: dict) -> tuple[str, str, str, str]:
    return row["id"], entry["vault"], entry["path"], entry["heading"]


def _rate(count: int, total: int) -> float:
    return round(100 * count / total, 1) if total else 0.0
