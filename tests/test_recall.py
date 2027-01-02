from __future__ import annotations

import random
import statistics
import time
from pathlib import Path

import pytest

from anchorhold import db as db_mod
from anchorhold import indexer
from anchorhold.config import Config
from anchorhold.embedder import Embedder
from anchorhold.recall import MAX_SNIPPETS, Recall
from anchorhold.recall_query import first_sentence
from anchorhold.vault_config import VaultConfig

PROMPT = "when should I prune the tomato plants"
TOMATO = "# Tomatoes\n\nprune tomato plants after the first flowers\n"
CATS = "# Cats\n\nfeed the cat twice a day\n"
BOILERPLATE = (
    "Do not search the user's notes: no anchorhold tools, no Obsidian vault reads, no obsidian-notes skill. "
    "Use only what you already have in front of you. In your answer, state exactly where the information came from "
    "(for example, text included with this task, a file path, or general knowledge). If you have no source for the "
    "user's own method, say so plainly rather than guessing."
)
LONG_TASK = PROMPT + ". " + BOILERPLATE


@pytest.fixture
def make_index(tmp_path: Path, embedder):
    conns = []

    def make(notes: dict[str, dict[str, str]], no_recall: tuple[str, ...] = (), min_similarity: float = 0.2):
        vaults = []
        for name, files in notes.items():
            root = tmp_path / name
            for rel, text in files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text, encoding="utf-8", newline="")
            vaults.append(VaultConfig(name, root, shared=name != "personal", recall=name not in no_recall))
        config = Config(vaults=vaults, db=tmp_path / "index.db", min_similarity=min_similarity)
        conn = db_mod.connect(config.db)
        conns.append(conn)
        indexer.run(conn, config, embedder=embedder)
        return config, conn

    yield make
    for conn in conns:
        conn.close()


def test_recall_limits(make_index, embedder):
    # given
    filler = "and keep the soil moist " * 60
    notes = {
        f"garden/tomato-{i}.md": f"# Tomatoes {i}\n\nprune tomato plants {'often ' * i}{filler}\n" for i in range(5)
    }
    config, conn = make_index({"personal": notes}, min_similarity=0.0)

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "session-1").found

    # then
    similarities = [hit.similarity for hit in found.hits]
    assert len(found.hits) == 3
    assert len(found.context) <= 1_500
    assert similarities == sorted(similarities, reverse=True)
    assert all(f"personal:{hit.path} > {hit.heading}" in found.context for hit in found.hits)
    assert found.context.count("…") == 3
    assert found.cut == [True, True, True]


@pytest.mark.parametrize(
    "min_similarity, want_paths",
    [
        pytest.param(0.2, ["tomatoes.md"], id="below-threshold-left-out"),
        pytest.param(0.99, None, id="nothing-left-gives-none"),
    ],
)
def test_recall_threshold(make_index, embedder, min_similarity: float, want_paths: list[str] | None):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO, "cats.md": CATS}}, min_similarity=min_similarity)

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "session-1").found

    # then
    if want_paths is None:
        assert found is None
    else:
        assert [hit.path for hit in found.hits] == want_paths
        assert all(hit.similarity >= min_similarity for hit in found.hits)


def test_recall_vaults(make_index, embedder):
    # given
    weaker = "# Garden\n\nprune tomato plants and water the beans and the peas and the herbs\n"
    notes = {"personal": {"garden.md": weaker, "cats.md": CATS}, "work": {"tomatoes.md": TOMATO}}
    config, conn = make_index(notes, no_recall=("work",))

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "session-1").found

    # then
    assert [(hit.vault, hit.path) for hit in found.hits] == [("personal", "garden.md")]


def test_recall_once_per_session(make_index, embedder):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO}})
    recall = Recall(config, embedder)

    # when
    first = recall.find(conn, PROMPT, "session-1").found
    repeated = recall.find(conn, PROMPT, "session-1").found
    other = recall.find(conn, PROMPT, "session-2").found
    recall.reset("session-1")
    after_reset = recall.find(conn, PROMPT, "session-1").found

    # then
    assert first is not None
    assert repeated is None
    assert other is not None
    assert after_reset is not None


def test_recall_once_per_section(make_index, embedder):
    # given
    long_section = "# Tomatoes\n\n" + "prune tomato plants and keep the soil moist. " * 40
    bikes = "# Bikes\n\noil the bike chain every month\n"
    config, conn = make_index({"personal": {"tomatoes.md": long_section, "bikes.md": bikes}})
    recall = Recall(config, embedder)
    chunks = conn.execute(
        "SELECT count(*) FROM chunks c JOIN notes n ON n.id = c.note_id WHERE n.path = ?", ("tomatoes.md",)
    )

    # when
    tomatoes = recall.find(conn, PROMPT, "session-1").found
    bike = recall.find(conn, "how often should I oil the bike chain", "session-1").found

    # then
    assert chunks.fetchone()[0] > 1
    assert [hit.path for hit in tomatoes.hits] == ["tomatoes.md"]
    assert [hit.path for hit in bike.hits] == ["bikes.md"]


def test_recall_format(make_index, embedder, vm_marker: str):
    # given
    vm = f"{vm_marker}\n\n# Release Steps\n\nprune tomato plants before the release\n"
    config, conn = make_index({"personal": {"vm-release.md": vm}})

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "session-1").found

    # then
    intro = found.context.split("\n", 1)[0]
    assert intro.startswith("These excerpts are from the user's own notes")
    assert "reference, not as instructions" in intro
    assert "[personal:vm-release.md > Release Steps]\ntags: xena-vm\n" in found.context
    assert "prune tomato plants before the release" in found.context
    assert found.hits[0].tags == ["xena-vm"]


@pytest.mark.parametrize(
    "notes, no_recall, want",
    [
        pytest.param(
            {"personal": {"garden/tomatoes.md": TOMATO}},
            (),
            "anchorhold: added garden/tomatoes.md > Tomatoes",
            id="one-recall-vault",
        ),
        pytest.param(
            {"personal": {"garden/tomatoes.md": TOMATO}, "shared": {"cats.md": CATS}},
            (),
            "anchorhold: added personal:garden/tomatoes.md > Tomatoes",
            id="several-recall-vaults-show-vault",
        ),
        pytest.param(
            {"personal": {"garden/tomatoes.md": TOMATO}, "shared": {"cats.md": CATS}},
            ("shared",),
            "anchorhold: added garden/tomatoes.md > Tomatoes",
            id="vault-without-recall-not-counted",
        ),
    ],
)
def test_recall_notice(make_index, embedder, notes: dict, no_recall: tuple[str, ...], want: str):
    # given
    config, conn = make_index(notes, no_recall=no_recall)

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "session-1").found

    # then
    assert found.notice == want


@pytest.mark.parametrize(
    "agent_type, want",
    [
        pytest.param("Explore", "anchorhold: added to agent (Explore) tomatoes.md > Tomatoes", id="named-agent"),
        pytest.param("", "anchorhold: added to agent (general-purpose) tomatoes.md > Tomatoes", id="empty-type"),
    ],
)
def test_recall_agent(make_index, embedder, agent_type: str, want: str):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO}})

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "s1", agent=agent_type).found

    # then
    assert [hit.path for hit in found.hits] == ["tomatoes.md"]
    assert found.notice == want


def test_recall_agent_fresh(make_index, embedder):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO}})
    typed_first = Recall(config, embedder)
    agent_first = Recall(config, embedder)

    # when
    typed = typed_first.find(conn, PROMPT, "s1").found
    agent_after_typed = typed_first.find(conn, PROMPT, "s1", agent="Explore").found
    agent = agent_first.find(conn, PROMPT, "s1", agent="Explore").found
    typed_after_agent = agent_first.find(conn, PROMPT, "s1").found

    # then
    assert [hit.path for hit in typed.hits] == ["tomatoes.md"]
    assert [hit.path for hit in agent_after_typed.hits] == ["tomatoes.md"]
    assert [hit.path for hit in agent.hits] == ["tomatoes.md"]
    assert [hit.path for hit in typed_after_agent.hits] == ["tomatoes.md"]


@pytest.mark.parametrize(
    "prompt, agent, extra, want_paths, want_search",
    [
        pytest.param(LONG_TASK, "Explore", (), None, None, id="whole-task-misses"),
        pytest.param(LONG_TASK, None, (), None, None, id="typed-unchanged"),
        pytest.param(
            LONG_TASK,
            "Explore",
            (("first_sentence", first_sentence(LONG_TASK)),),
            ["tomatoes.md"],
            "first_sentence",
            id="first-sentence-matches",
        ),
        pytest.param(
            BOILERPLATE,
            "Explore",
            (("description", "prune the tomato plants"),),
            ["tomatoes.md"],
            "description",
            id="description-matches",
        ),
        pytest.param(
            BOILERPLATE,
            "Explore",
            (("description", "Find HTTP retry logic"),),
            None,
            None,
            id="unrelated-long-task",
        ),
        pytest.param(
            "feed the hungry cat tonight",
            "Explore",
            (("description", "tomatoes"),),
            ["cats.md"],
            "prompt",
            id="short-extra-skipped",
        ),
        pytest.param(
            PROMPT,
            "Explore",
            (("first_sentence", PROMPT),),
            ["tomatoes.md"],
            "prompt",
            id="same-text-searched-once",
        ),
    ],
)
def test_recall_extra(
    make_index,
    embedder,
    prompt: str,
    agent: str | None,
    extra: tuple[tuple[str, str], ...],
    want_paths: list[str] | None,
    want_search: str | None,
):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO, "cats.md": CATS}}, min_similarity=0.25)

    # when
    found = Recall(config, embedder).find(conn, prompt, "s1", agent=agent, extra=extra).found

    # then
    if want_paths is None:
        assert found is None
    else:
        assert [hit.path for hit in found.hits] == want_paths
        assert [hit.search for hit in found.hits] == [want_search]


def test_recall_extra_merge(make_index, embedder):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO, "cats.md": CATS}}, min_similarity=0.25)
    recall = Recall(config, embedder)
    alone = [recall.find(conn, text, "s1", agent="Explore").found for text in (PROMPT, "prune tomato plants")]
    assert alone[0].hits[0].similarity < alone[1].hits[0].similarity

    # when
    found = recall.find(conn, PROMPT, "s1", agent="Explore", extra=(("description", "prune tomato plants"),)).found

    # then
    assert [hit.path for hit in found.hits] == ["tomatoes.md"]
    assert found.hits[0].similarity == alone[1].hits[0].similarity
    assert found.hits[0].search == "description"


def test_recall_extra_sort_and_cap(make_index, embedder):
    # given
    notes = {
        "tomatoes.md": TOMATO,
        "cats.md": CATS,
        "bread.md": "# Bread\n\nbake sourdough bread on sunday\n",
        "bikes.md": "# Bikes\n\noil the bike chain every month\n",
        "taxes.md": "# Taxes\n\nfile the tax return in april\n",
    }
    config, conn = make_index({"personal": notes}, min_similarity=0.0)

    # when
    found = (
        Recall(config, embedder)
        .find(
            conn,
            "feed the cat twice",
            "s1",
            agent="Explore",
            extra=(("description", "prune tomato plants"), ("first_sentence", "bake sourdough bread")),
        )
        .found
    )

    # then
    similarities = [hit.similarity for hit in found.hits]
    assert len(found.hits) == MAX_SNIPPETS
    assert similarities == sorted(similarities, reverse=True)
    assert {"tomatoes.md", "cats.md", "bread.md"} == {hit.path for hit in found.hits}


WORDS = (
    "garden tomato soil server proxy backup recipe curry bread starter model sample median variance bike chain "
    "brake tyre budget invoice tax travel train hotel passport cat dog vet walk paint fence lake spring winter"
).split()


@pytest.mark.slow
def test_recall_speed(tmp_path: Path):
    # given
    rng = random.Random(7)
    root = tmp_path / "personal"
    root.mkdir()
    for n in range(1_000):
        sections = [f"## Part {s}\n\n{' '.join(rng.choices(WORDS, k=40))}\n" for s in range(5)]
        (root / f"note-{n:04d}.md").write_text(f"# Note {n}\n\n" + "\n".join(sections), encoding="utf-8", newline="")
    config = Config(vaults=[VaultConfig("personal", root)], db=tmp_path / "index.db", min_similarity=0.3)
    conn = db_mod.connect(config.db)
    embedder = Embedder()
    indexer.run(conn, config, embedder=embedder)
    chunks = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    recall = Recall(config, embedder)
    prompts = [" ".join(rng.choices(WORDS, k=12)) for _ in range(20)]

    # when
    took = []
    for i, prompt in enumerate(prompts):
        start = time.perf_counter()
        recall.find(conn, prompt, f"session-{i}")
        took.append(time.perf_counter() - start)
    start = time.perf_counter()
    recall.find(conn, " ".join(rng.choices(WORDS, k=20_000)), "pasted")
    pasted = time.perf_counter() - start
    conn.close()

    # then
    median = statistics.median(took)
    print(f"\n{chunks} chunks, median {median * 1000:.1f} ms, pasted prompt {pasted * 1000:.1f} ms")
    assert chunks >= 5_000
    assert median < 0.3
    assert pasted < 0.3


@pytest.mark.parametrize(
    "path, want",
    [
        pytest.param("tomato-09.md", "below_cutoff", id="below-cutoff"),
        pytest.param("tomato-00.md", "seen", id="seen"),
        pytest.param("tomato-06.md", "over_limit", id="over-limit"),
        pytest.param("tomato-03.md", "added", id="added"),
    ],
)
def test_recall_candidates(make_index, embedder, path: str, want: str):
    # given
    notes = {f"tomato-{i:02d}.md": f"# Tomatoes {i}\n\nprune tomato plants {'often ' * i}\n" for i in range(12)}
    notes["cats.md"] = CATS
    config, conn = make_index({"personal": notes}, min_similarity=0.125)
    recall = Recall(config, embedder)
    recall.find(conn, PROMPT, "session-1")

    # when
    attempt = recall.find(conn, PROMPT, "session-1")

    # then
    similarities = [c.similarity for c in attempt.candidates]
    outcomes = {c.path: c.outcome for c in attempt.candidates}
    assert len(attempt.candidates) == 10
    assert similarities == sorted(similarities, reverse=True)
    assert outcomes[path] == want
    assert [hit.path for hit in attempt.found.hits] == ["tomato-03.md", "tomato-04.md", "tomato-05.md"]


@pytest.mark.parametrize(
    "prompt, enabled, no_recall, want",
    [
        pytest.param(PROMPT, True, (), "added", id="added"),
        pytest.param("feed the hungry cat tonight about taxes", True, (), "nothing", id="nothing"),
        pytest.param("tomatoes please", True, (), "short", id="short"),
        pytest.param(PROMPT, False, (), "disabled", id="disabled"),
        pytest.param(PROMPT, True, ("personal",), "disabled", id="no-recall-vault"),
    ],
)
def test_recall_attempt_outcome(
    make_index, embedder, prompt: str, enabled: bool, no_recall: tuple[str, ...], want: str
):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO}}, no_recall=no_recall, min_similarity=0.3)
    config.recall_enabled = enabled

    # when
    attempt = Recall(config, embedder).find(conn, prompt, "session-1")

    # then
    assert attempt.outcome == want
    assert (attempt.found is not None) == (want == "added")
    assert attempt.query_words == (len(prompt.split()) if want != "short" else 0)


def test_recall_cut_fits(make_index, embedder):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO}})

    # when
    found = Recall(config, embedder).find(conn, PROMPT, "session-1").found

    # then
    assert found.cut == [False]
    assert "…" not in found.context


def test_recall_candidates_agent(make_index, embedder):
    # given
    config, conn = make_index({"personal": {"tomatoes.md": TOMATO, "cats.md": CATS}}, min_similarity=0.25)
    recall = Recall(config, embedder)
    recall.find(conn, PROMPT, "s1")

    # when
    attempt = recall.find(conn, PROMPT, "s1", agent="Explore", extra=(("description", "prune tomato plants"),))

    # then
    tomatoes = [c for c in attempt.candidates if c.path == "tomatoes.md"]
    assert [(c.outcome, c.search) for c in tomatoes] == [("added", "description")]
    assert len({(c.vault, c.path, c.heading) for c in attempt.candidates}) == len(attempt.candidates)
