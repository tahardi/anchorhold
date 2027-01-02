"""CLI: index / search / get / status / config / eval. Stdlib argparse to keep startup fast."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import traceback
from pathlib import Path
from typing import TextIO

from . import config as config_mod
from . import db as db_mod
from . import eval_cli
from .chunker import sections
from .eval_data import EvalError
from .index_lock import IndexBusyError
from .reader import ReadError, locate, match_sections, read_note
from .watch_lock import is_watching

MAX_LOG_BYTES = 1_000_000
WAIT_NOTICE_SECONDS = 1.0
LOG_PATH = Path("~/.local/state/anchorhold/cron.log").expanduser()


def main(argv: list[str] | None = None) -> int:
    _use_utf8(sys.stdout)
    _use_utf8(sys.stderr)
    _use_utf8(sys.stdin, encoding="utf-8-sig", errors="strict")
    parser = argparse.ArgumentParser(prog="anchorhold", description="Search your Obsidian vault from the terminal")
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="incrementally index the vault")
    p_index.add_argument("--full", action="store_true", help="drop and rebuild the whole index")
    p_index.add_argument("--quiet", action="store_true", help="print only when work happened (for cron)")
    p_index.add_argument(
        "--log",
        type=_expanded_path,
        help="trim this .log file when it is over 1 MB, then append the command's output to it",
    )

    p_search = sub.add_parser("search", help="hybrid keyword+semantic search")
    p_search.add_argument("query")
    p_search.add_argument("-n", "--limit", type=int, default=None)
    mode = p_search.add_mutually_exclusive_group()
    mode.add_argument("--keyword", action="store_true", help="FTS5 only (fast, no model load)")
    mode.add_argument("--semantic", action="store_true", help="vector only")
    p_search.add_argument("--tag", action="append", default=[], help="filter by note tag (repeatable)")
    p_search.add_argument("--chunks", action="store_true", help="return every matching chunk, not best-per-note")
    p_search.add_argument("--vault", help="search only this vault")
    p_search.add_argument("--json", action="store_true")

    p_get = sub.add_parser("get", help="print a note (or one section) from the vault")
    p_get.add_argument("path", help="vault-relative path (unique suffix ok)")
    p_get.add_argument(
        "--heading",
        help=(
            "only the section whose heading or heading path equals this, with its subsections, "
            "or else every section whose heading path contains it, plus any text above the first heading"
        ),
    )
    p_get.add_argument("--vault", help="read from this vault when the path matches in several")
    p_get.add_argument("--json", action="store_true")

    p_status = sub.add_parser("status", help="index freshness and counts")
    p_status.add_argument("--json", action="store_true")
    p_status.add_argument("--skipped", action="store_true", help="list each skipped file and why")

    p_write = sub.add_parser("write", help="create or update a note (guard-railed), then reindex")
    p_write.add_argument("path", help="vault-relative path; .md added if missing")
    p_write.add_argument("--vault", help="write to this vault (default: the first vault that is not shared)")
    p_write.add_argument("--content", help="note body (default: read from stdin)")
    wmode = p_write.add_mutually_exclusive_group()
    wmode.add_argument("--overwrite", action="store_true", help="replace an existing note")
    wmode.add_argument("--append", action="store_true", help="append to the note (create if missing)")
    p_write.add_argument("--no-index", action="store_true", help="skip the post-write reindex")

    p_config = sub.add_parser("config", help="show or save settings")
    config_sub = p_config.add_subparsers(dest="config_command", required=True)
    p_show = config_sub.add_parser("show", help="print every setting, defaults included")
    p_show.add_argument("--json", action="store_true")
    config_sub.add_parser("set", help="save settings from a JSON object on stdin")

    eval_cli.add_parser(sub)

    args = parser.parse_args(argv)

    try:
        if args.command == "config":
            return _cmd_config(args)
        if args.command == "eval":
            return eval_cli.run(args)
        return _run(args)
    except (config_mod.ConfigError, db_mod.RebuildError, EvalError) as e:
        print(e, file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    if args.command == "index":
        return _cmd_index(args)
    cfg = config_mod.load()
    if args.command == "write":
        return _cmd_write(cfg, args)
    conn = db_mod.connect(cfg.db)
    try:
        if args.command == "search":
            return _cmd_search(conn, cfg, args)
        if args.command == "get":
            return _cmd_get(conn, cfg, args)
        if args.command == "status":
            return _cmd_status(conn, cfg, args)
    finally:
        conn.close()
    return 2


def _cmd_config(args: argparse.Namespace) -> int:
    import yaml

    from . import config_file

    if args.config_command == "show":
        data = config_file.to_data(config_mod.load())
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            sys.stdout.write(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        return 0
    try:
        data = json.loads(sys.stdin.read())
    except (UnicodeDecodeError, json.JSONDecodeError):
        data = None
    if not isinstance(data, dict):
        raise config_mod.ConfigError("saving config: expected a JSON object on stdin")
    reindex = config_file.save(data)
    print(json.dumps({"saved": str(config_mod.CONFIG_PATH), "reindex": reindex}))
    return 0


def _cmd_index(args: argparse.Namespace) -> int:
    if args.log is None:
        _truncate_log(LOG_PATH)
        return _run_index(config_mod.load(), args)
    if args.log.suffix.lower() != ".log":
        print(f"rejected: --log path must end in .log: {args.log}", file=sys.stderr)
        return 2
    _truncate_log(args.log)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("a", encoding="utf-8", newline="") as sink:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            try:
                return _run_index(config_mod.load(), args)
            except config_mod.ConfigError as e:
                print(e, file=sys.stderr)
                return 2
            except Exception:
                traceback.print_exc()
                return 1


def _run_index(cfg: config_mod.Config, args: argparse.Namespace) -> int:
    from . import indexer

    conn = db_mod.connect(cfg.db)
    try:
        try:
            stats = indexer.run(conn, cfg, full=args.full, lock_timeout=WAIT_NOTICE_SECONDS)
        except IndexBusyError:
            print("waiting for another index run", file=sys.stderr)
            stats = indexer.run(conn, cfg, full=args.full)
    finally:
        conn.close()
    for w in stats.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if not args.quiet or stats.changed:
        print(
            f"indexed: +{stats.added} ~{stats.updated} -{stats.deleted} "
            f"(unchanged {stats.unchanged}, chunks {stats.chunks}, embedded {stats.embedded})"
        )
    return 0


def _cmd_write(cfg, args) -> int:
    from . import indexer, writer

    try:
        content = args.content if args.content is not None else sys.stdin.read()
    except UnicodeDecodeError:
        print("rejected: piped text is not valid UTF-8; nothing was written", file=sys.stderr)
        return 1
    mode = "overwrite" if args.overwrite else "append" if args.append else "create"
    try:
        result = writer.write_note(cfg, args.path, content, mode=mode, vault=args.vault)
    except writer.WriteError as e:
        print(f"rejected: {e}", file=sys.stderr)
        return 1
    verb = "created" if result.created else {"overwrite": "overwrote", "append": "appended"}[mode]
    print(f"{verb}: {result.vault}:{result.path}")
    if args.no_index:
        return 0
    conn = db_mod.connect(cfg.db)
    try:
        stats = indexer.run(conn, cfg, lock_timeout=indexer.SAVE_LOCK_TIMEOUT)
    except IndexBusyError:
        print("saved; the index will catch up", file=sys.stderr)
        return 0
    finally:
        conn.close()
    for w in stats.warnings:
        print(f"warning: {w}", file=sys.stderr)
    return 0


def _cmd_search(conn, cfg, args) -> int:
    from . import search as search_mod

    if args.vault and cfg.vault(args.vault) is None:
        print(f"searching: no vault named: {args.vault}", file=sys.stderr)
        return 1
    mode = "keyword" if args.keyword else "semantic" if args.semantic else "hybrid"
    results = search_mod.search(
        conn,
        args.query,
        limit=args.limit or cfg.default_limit,
        mode=mode,
        tags=args.tag,
        vaults=[args.vault] if args.vault else None,
        collapse=not args.chunks,
    )
    if args.json:
        print(json.dumps([r.to_dict() for r in results], indent=2))
        return 0
    if not results:
        print("no results")
        return 1
    for r in results:
        loc = f"{r.vault}:{r.path}" + (f" § {r.heading_path}" if r.heading_path else "")
        print(f"{r.score:.4f}  {loc}  (~{r.token_estimate} tok, {'+'.join(r.sources)})")
        print(f"        {r.snippet}")
    return 0


def _cmd_get(conn, cfg, args) -> int:
    try:
        row, file = locate(conn, cfg, args.path, args.vault)
    except ReadError as e:
        print(e, file=sys.stderr)
        return 1

    try:
        text = read_note(file, args.heading)
    except FileNotFoundError:
        print(f"reading note: note not found: {args.path}", file=sys.stderr)
        return 1

    if text is None:
        print(f"no section matching heading: {args.heading}", file=sys.stderr)
        return 1

    if args.json:
        raw = file.read_text(encoding="utf-8")
        matched = match_sections(raw, args.heading) if args.heading else sections(raw)
        print(
            json.dumps(
                {
                    "vault": row["vault"],
                    "path": row["path"],
                    "title": row["title"],
                    "tags": json.loads(row["tags"]),
                    "sections": [{"heading": s[0], "text": s[4]} for s in matched],
                },
                indent=2,
            )
        )
        return 0

    print(f"# {row['title']}  ({row['vault']}:{row['path']})")
    tags = json.loads(row["tags"])
    if tags:
        print(f"tags: {', '.join(tags)}")

    sys.stdout.write(text)
    return 0


def _cmd_status(conn, cfg, args) -> int:
    if args.skipped:
        rows = [dict(r) for r in db_mod.list_skipped(conn)]
        if args.json:
            print(json.dumps(rows, indent=2))
            return 0
        for r in rows:
            print(f"{r['vault']}:{r['path']}  {r['reason']}")
        if not rows:
            print("no skipped files")
        return 0
    info = db_mod.status(conn)
    write_vault = cfg.write_vault()
    info["vault"] = str(write_vault.path) if write_vault else None
    info["vault_exists"] = bool(write_vault and write_vault.path.is_dir())
    info["db"] = str(cfg.db)
    info["vaults"] = db_mod.vault_status(conn, cfg)
    info["watching"] = is_watching(cfg.db)
    if args.json:
        print(json.dumps(info, indent=2))
        return 0
    warnings, vaults = info.pop("warnings"), info.pop("vaults")
    for k, v in info.items():
        print(f"{k}: {v}")
    for v in vaults:
        state = (
            ("shared" if v["shared"] else "private")
            + (", recall on" if v["recall"] else ", recall off")
            + ("" if v["exists"] else ", missing")
        )
        skipped = ", ".join(f"{n} {_plural(reason, n)}" for reason, n in v["skipped"].items()) or "none"
        print(f"vault {v['name']}: {v['path']} ({state})")
        print(f"  notes {v['notes']}, links {v['links']}, skipped: {skipped}")
    for w in warnings:
        print(f"warning: {w}")
    return 0


def _plural(reason: str, count: int) -> str:
    return reason.replace("copy", "copies") if count != 1 else reason


def _expanded_path(value: str) -> Path:
    return Path(value).expanduser()


def _use_utf8(stream: TextIO, encoding: str = "utf-8", errors: str = "replace") -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding=encoding, errors=errors)


def _truncate_log(log: Path) -> None:
    try:
        if log.is_file() and log.stat().st_size > MAX_LOG_BYTES:
            tail = log.read_bytes()[-MAX_LOG_BYTES // 2 :]
            log.write_bytes(tail)
    except OSError:
        pass


if __name__ == "__main__":
    sys.exit(main())
