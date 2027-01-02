from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from . import __version__
from .embedder import Embedder
from .eval_data import DEFAULT_FOLDER, EvalError, append_jsonl, pair_key, read_jsonl

PROJECTS = Path("~/.claude/projects").expanduser()
RUN_NAME = re.compile(r"[A-Za-z0-9._-]+")


def add_parser(sub: argparse._SubParsersAction) -> None:
    p_eval = sub.add_parser("eval", help="build the automatic read test from real prompts")
    eval_sub = p_eval.add_subparsers(dest="eval_command", required=True)
    commands = {
        "freeze": "copy the configured vaults and index the copy",
        "collect": "collect whole sessions of prompts from Claude Code's session files",
        "pool": "list candidate sections for each collected prompt",
        "suggest": "ask Claude to suggest a grade for every pair",
        "grade": "grade each pair in the terminal, starting from Claude's suggestion",
        "split": "freeze the grades and split sessions into tune and score",
        "run": "replay the graded prompts through automatic read and score it",
    }
    parsers = {name: eval_sub.add_parser(name, help=text) for name, text in commands.items()}
    for parser in parsers.values():
        parser.add_argument("--folder", type=_path, help=f"eval data folder (default: {DEFAULT_FOLDER})")
    collect = parsers["collect"]
    collect.add_argument("--since", type=date.fromisoformat, required=True, help="first day, YYYY-MM-DD")
    collect.add_argument("--until", type=date.fromisoformat, required=True, help="last day, YYYY-MM-DD")
    collect.add_argument("--prompts", type=int, default=300, help="collect until the folder holds this many")
    collect.add_argument("--seed", type=int, default=0, help="shuffle seed; the same seed picks the same sessions")
    collect.add_argument("--projects", type=_path, default=PROJECTS, help=f"session folder (default: {PROJECTS})")
    parsers["suggest"].add_argument("--batch", type=int, default=5, help="prompts per Claude call")
    parsers["split"].add_argument("--seed", type=int, default=0, help="shuffle seed for the split")
    run_parser = parsers["run"]
    run_parser.add_argument("--name", required=True, help="name of the run; saved as results/NAME.json")
    run_parser.add_argument("--settings", type=_path, help="YAML file of recall settings that override the frozen ones")
    run_parser.add_argument("--set", choices=("tune", "score"), default="score", help="sessions to replay")


def run(args: argparse.Namespace) -> int:
    folder = args.folder or DEFAULT_FOLDER
    if not folder.is_dir():
        folder.mkdir(mode=0o700, parents=True)
    elif sys.platform != "win32" and folder.stat().st_mode & 0o077:
        print(f"warning: {folder} can be read by other users; run chmod 700 on it", file=sys.stderr)
    if args.eval_command == "freeze":
        from . import config, eval_freeze

        cfg = config.load()
        stats = eval_freeze.freeze(folder, cfg)
        for warning in stats.warnings:
            print(f"warning: {warning}", file=sys.stderr)
        print(f"froze {len(cfg.vaults)} vaults into {folder}; chunks {stats.chunks}")
    elif args.eval_command == "collect":
        from . import eval_sessions

        misses = len(read_jsonl(folder / "possible_misses.jsonl"))
        sessions, prompts = eval_sessions.collect(
            folder,
            args.projects,
            args.since,
            args.until,
            prompts=args.prompts,
            seed=args.seed,
        )
        misses = len(read_jsonl(folder / "possible_misses.jsonl")) - misses
        print(f"collected {sessions} sessions, {prompts} prompts; {misses} possible misses")
    elif args.eval_command == "pool":
        from . import eval_pool

        prompts, pairs = eval_pool.build_pool(folder)
        print(f"pooled {prompts:,} prompts, {pairs:,} pairs")
    elif args.eval_command == "suggest":
        from . import eval_suggest

        calls, pairs, cost = eval_suggest.suggest(folder, batch=args.batch)
        print(f"suggested {pairs:,} pairs in {calls:,} calls, ${cost:.2f}" if calls else "nothing to suggest")
    elif args.eval_command == "grade":
        from . import eval_grade

        count = eval_grade.grade_pairs(folder)
        print(f"graded {count:,} pairs; {eval_grade.remaining(folder):,} left")
    elif args.eval_command == "run":
        return run_version(args)
    else:
        from . import eval_split

        result = eval_split.split(folder, seed=args.seed)
        print(f"tune {len(result['tune'])} sessions, score {len(result['score'])} sessions")
    return 0


def run_version(args: argparse.Namespace, embedder: Embedder | None = None) -> int:
    from . import config_file, db, eval_pool, eval_replay, eval_score, eval_version
    from .eval_data import set_sessions
    from .recall import Hit

    if not RUN_NAME.fullmatch(args.name):
        raise EvalError("saving results: name must be letters, digits, '.', '_' or '-'")
    folder = args.folder or DEFAULT_FOLDER
    settings = eval_version.read_settings(args.settings) if args.settings else {}
    cfg = eval_version.frozen_version(folder, settings)
    sessions = set_sessions(folder, args.set)
    prompts = [p for p in read_jsonl(folder / "prompts.jsonl") if p["session_id"] in sessions]
    embedder = embedder or Embedder()
    conn = db.connect(cfg.db)
    try:
        rows, first_ms = eval_replay.replay(conn, cfg, embedder, prompts)
    finally:
        conn.close()
    grades = read_jsonl(folder / "grades.jsonl")
    metrics = eval_score.score(rows, grades)
    magnets = eval_score.magnets(rows)
    missing = eval_score.ungraded(rows, grades)
    pooled = {pair_key(row) for row in read_jsonl(folder / "pool.jsonl")}
    new = [
        {
            "prompt_id": m["prompt_id"],
            "vault": m["vault"],
            "path": m["path"],
            "heading": m["heading"],
            "text": m["text"],
            "from": "run",
            "excerpt_chars": eval_pool.excerpt_chars(
                Hit(m["vault"], m["path"], m["heading"], m["tags"], m["text"], 0.0)
            ),
        }
        for m in missing
        if pair_key(m) not in pooled
    ]
    if new:
        append_jsonl(folder / "pool.jsonl", new)
    commit, dirty = _commit()
    result = {
        "name": args.name,
        "commit": commit,
        "dirty": dirty,
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "set": args.set,
        "settings": settings,
        "recall": config_file.to_data(cfg)["recall"],
        "model": embedder.model_name,
        "version": __version__,
        "first_ms": first_ms,
        "prompts": rows,
        "metrics": metrics,
        "magnets": magnets,
        "ungraded": missing,
    }
    path = folder / "results" / f"{args.name}.json"
    path.parent.mkdir(exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="")
    os.replace(temp, path)
    _print_run(result, len({row["session_id"] for row in rows}), path)
    return 0


def _print_run(result: dict, sessions: int, path: Path) -> None:
    m = result["metrics"]
    print(f"run {result['name']}: {m['prompts']} prompts in {sessions} sessions from the {result['set']} set")
    print(f"helpful-hit rate {m['helpful_hit_rate']}% ({m['hits']} of {m['helpful_prompts']} helpful prompts)")
    print(f"noise rate {m['noise_rate']}% ({m['noisy_prompts']} of {m['prompts']} prompts)")
    print(f"distracting rate {m['distracting_rate']}% ({m['distracting_prompts']} of {m['prompts']} prompts)")
    print(f"precision {m['precision']}% ({m['helpful_added']} of {m['added']} added sections)")
    print(f"wasted tokens {m['wasted_tokens']} per prompt")
    print(
        f"excerpt enough {m['excerpt_enough']}% ({m['excerpt_enough_count']} of {m['helpful_added']} helpful sections)"
    )
    print(f"magnets: {len(result['magnets'])}")
    for magnet in result["magnets"]:
        print(f"  {_label(magnet)}: {magnet['sessions']} sessions ({magnet['share']}%)")
    print(f"ungraded: {len(result['ungraded'])}")
    for row in result["ungraded"]:
        print(f"  {row['prompt_id']} {_label(row)}")
    print(f"saved: {path}")


def _label(row: dict) -> str:
    where = f"{row['vault']}:{row['path']}"
    return f"{where} > {row['heading']}" if row["heading"] else where


def _commit() -> tuple[str, bool]:
    package = Path(__file__).parent
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=package,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=package,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return "unknown", False
    return commit, bool(status.strip())


def _path(value: str) -> Path:
    return Path(value).expanduser()
