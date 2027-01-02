from __future__ import annotations

from pathlib import Path

import pytest

from anchorhold import db as db_mod
from anchorhold import eval_limits, indexer
from anchorhold.config import Config
from anchorhold.eval_limits import check_freshness, check_rows, nearest_rank, passed
from anchorhold.vault_config import VaultConfig

CONFIG = Config(
    vaults=[VaultConfig("public", Path("public")), VaultConfig("public-off", Path("public-off"), recall=False)],
    db=Path("index.db"),
)


def _section(path: str, vault: str = "public", tags: list[str] | None = None, tags_shown: bool = False) -> dict:
    return {"vault": vault, "path": path, "heading": "Notes", "tags": tags or [], "tags_shown": tags_shown}


def _row(
    turn: int,
    ms: float = 100.0,
    outcome: str = "nothing",
    added: list[dict] | None = None,
    chars: int = 0,
    session_id: str = "s1",
    kind: str = "topic_question",
    after_compact: bool = False,
) -> dict:
    return {
        "id": f"{session_id}:{turn}",
        "session_id": session_id,
        "turn": turn,
        "kind": kind,
        "after_compact": after_compact,
        "outcome": "added" if added else outcome,
        "ms": ms,
        "chars": chars,
        "added": added or [],
    }


def _calls(slow: list[float]) -> list[dict]:
    times = [100.0] * (20 - len(slow)) + slow
    return [_row(turn, ms) for turn, ms in enumerate(times)]


@pytest.mark.parametrize(
    "values, want",
    [
        pytest.param([float(v) for v in range(1, 21)], 19.0, id="p95-of-20"),
        pytest.param([5.0], 5.0, id="single"),
    ],
)
def test_nearest_rank(values: list[float], want: float):
    # when
    got = nearest_rank(values, 0.95)

    # then
    assert got == want


@pytest.mark.parametrize(
    "rows, failing",
    [
        pytest.param([_row(0), _row(1, added=[_section("a.md")], chars=400)], set(), id="all-pass"),
        pytest.param(_calls([1600.0, 1600.0]), {"speed"}, id="slow-p95"),
        pytest.param(_calls([3001.0]), {"speed"}, id="slow-worst"),
        pytest.param([_row(0), _row(1, 9000.0, outcome="short")], set(), id="short-ignored"),
        pytest.param(
            [_row(0, added=[_section(f"{n}.md") for n in range(4)], chars=800)],
            {"tokens"},
            id="too-many-sections",
        ),
        pytest.param([_row(0, added=[_section("a.md")], chars=2404)], {"tokens"}, id="too-many-tokens"),
        pytest.param([_row(0, added=[_section("a.md", vault="public-off")])], {"recall_off"}, id="recall-off"),
        pytest.param([_row(0, added=[_section("vm.md", tags=["xena-vm"])])], {"xena_vm"}, id="xena-tag-missing"),
        pytest.param(
            [_row(0, added=[_section("a.md")]), _row(1, added=[_section("a.md")])],
            {"repeats"},
            id="repeat",
        ),
        pytest.param(
            [_row(0, added=[_section("a.md")]), _row(1, added=[_section("a.md")], after_compact=True)],
            set(),
            id="repeat-after-compact",
        ),
        pytest.param(
            [_row(0, added=[_section("a.md")]), _row(1, added=[_section("a.md")], kind="agent")],
            set(),
            id="agent-repeat-allowed",
        ),
        pytest.param(
            [
                *_calls([1500.0, 3000.0]),
                _row(20, added=[_section("a.md"), _section("b.md"), _section("c.md")], chars=2403),
            ],
            set(),
            id="at-limits",
        ),
        pytest.param(
            [_row(0, added=[_section("vm.md", tags=["xena-vm"], tags_shown=True)])],
            set(),
            id="xena-tag-shown",
        ),
        pytest.param(
            [_row(0, added=[_section("a.md")]), _row(0, added=[_section("a.md")], session_id="s2")],
            set(),
            id="repeat-other-session",
        ),
    ],
)
def test_check_rows(rows: list[dict], failing: set[str]):
    # when
    limits = check_rows(rows, CONFIG, first_ms=2500.0)

    # then
    assert set(limits) == {"speed", "tokens", "recall_off", "xena_vm", "repeats"}
    assert {key for key, check in limits.items() if not check["pass"]} == failing
    assert passed(limits) == (not failing)
    assert limits["speed"]["first_ms"] == 2500.0


class NeverWatching:
    made: list[NeverWatching] = []

    def __init__(self, config: Config, embedder) -> None:
        self.watching = False
        self.runs = 0
        self.stopped = False
        NeverWatching.made.append(self)

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.stopped = True


@pytest.mark.parametrize(
    "watcher, wait, want_edited",
    [
        pytest.param(None, 30.0, True, id="found"),
        pytest.param(NeverWatching, 0.5, False, id="watcher-never-starts"),
    ],
)
def test_check_freshness(
    tmp_path: Path,
    embedder,
    monkeypatch: pytest.MonkeyPatch,
    watcher: type | None,
    wait: float,
    want_edited: bool,
):
    # given
    root = tmp_path / "personal"
    root.mkdir()
    (root / "cats.md").write_text("# Cats\n\nfeed the cat twice a day\n", encoding="utf-8", newline="")
    config = Config(vaults=[VaultConfig("personal", root)], db=tmp_path / "index.db")
    conn = db_mod.connect(config.db)
    indexer.run(conn, config, embedder=embedder)
    NeverWatching.made.clear()
    if watcher is not None:
        monkeypatch.setattr(eval_limits, "Watcher", watcher)

    # when
    try:
        fresh = check_freshness(config, conn, embedder, "personal", wait=wait)
    finally:
        conn.close()

    # then
    assert fresh["saved"] is True
    assert (root / eval_limits.SAVED_NOTE).is_file()
    if want_edited:
        assert fresh["edited_s"] is not None and fresh["edited_s"] < 60
        assert fresh["pass"] is True
        assert (root / eval_limits.EDITED_NOTE).is_file()
    else:
        assert fresh["edited_s"] is None
        assert fresh["pass"] is False
        assert [w.stopped for w in NeverWatching.made] == [True]
