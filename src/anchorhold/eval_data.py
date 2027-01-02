from __future__ import annotations

import json
import os
from pathlib import Path

from . import config as config_mod
from .config import Config

DEFAULT_FOLDER = Path("~/.local/share/anchorhold-eval").expanduser()
GRADES = ("essential", "useful", "neutral", "distracting")
HELPFUL = {"essential", "useful"}
KINDS = ("topic_question", "project_task", "no_notes_task", "follow_up", "agent")
MIN_HELPFUL = 100


class EvalError(ValueError):
    pass


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for n, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                raise EvalError(f"reading {path.name}: line {n} is not JSON") from None
    return rows


def append_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
        f.flush()
        os.fsync(f.fileno())


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def pair_key(row: dict) -> tuple[str, str, str, str]:
    return row["prompt_id"], row["vault"], row["path"], row["heading"]


def graded(folder: Path) -> dict[tuple[str, str, str, str], dict]:
    return {pair_key(row): row for row in read_jsonl(folder / "grades.jsonl")}


def set_sessions(folder: Path, name: str) -> set[str]:
    path = folder / "split.json"
    if not path.is_file():
        raise EvalError(f"reading split.json: not found: {path}; run anchorhold eval split first")
    return set(json.loads(path.read_text(encoding="utf-8"))[name])


def frozen_config(folder: Path) -> Config:
    return config_mod.load(frozen_config_path(folder))


def frozen_config_path(folder: Path) -> Path:
    if os.environ.get("ANCHORHOLD_VAULT") or os.environ.get("ANCHORHOLD_DB"):
        raise EvalError("reading frozen config: ANCHORHOLD_VAULT or ANCHORHOLD_DB is set")
    path = folder / "config.yaml"
    if not path.is_file():
        raise EvalError(f"reading frozen config: no config.yaml in {folder}; run anchorhold eval freeze")
    return path


def check_open(folder: Path, doing: str) -> None:
    if (folder / "grades.frozen").exists():
        raise EvalError(f"{doing}: grades are frozen")


def pair_label(pair: dict) -> str:
    where = f"{pair['vault']}:{pair['path']}"
    return f"{where} > {pair['heading']}" if pair["heading"] else where


def prompts_before(prompts: list[dict], prompt: dict, count: int = 2) -> list[dict]:
    earlier = [p for p in prompts if p["session_id"] == prompt["session_id"] and p["turn"] < prompt["turn"]]
    return sorted(earlier, key=lambda p: p["turn"])[-count:]


def quote(text: str) -> str:
    return "\n".join(f"> {line}" for line in text.splitlines() or [""])
