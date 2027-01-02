from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .eval_data import DEFAULT_FOLDER, read_jsonl

PROJECTS = Path("~/.claude/projects").expanduser()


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
    else:
        from . import eval_split

        result = eval_split.split(folder, seed=args.seed)
        print(f"tune {len(result['tune'])} sessions, score {len(result['score'])} sessions")
    return 0


def _path(value: str) -> Path:
    return Path(value).expanduser()
