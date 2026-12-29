import pytest

from anchorhold.embedder import Embedder

GARDENING = [
    "Tomato seedlings need a sunny window and steady warmth before they move outside.",
    "Mulch the vegetable beds with straw to keep the soil moist through the summer.",
    "Prune the rose bushes in late winter, just above an outward facing bud.",
    "Compost made from kitchen scraps and fallen leaves feeds the garden all season.",
    "Water the squash at the base of the plant so the leaves stay dry and healthy.",
    "Plant garlic cloves in autumn, pointed end up, a hand's width apart.",
    "Aphids on the beans wash off with a firm spray from the hose.",
    "Rotate crops each year so the same family never grows in one bed twice in a row.",
]

SOURDOUGH = (
    "My sourdough starter lives in a jar on the counter. I feed it equal weights of flour and water "
    "every morning, and it doubles within a few hours when it is lively enough to leaven bread."
)


@pytest.mark.slow
def test_real_model_embeds_384():
    v = Embedder().embed_one("hello world")
    assert len(v) == 384


@pytest.mark.slow
def test_real_model_semantic_neighbors(conn, config):
    from anchorhold import indexer
    from anchorhold import search as search_mod

    e = Embedder()
    indexer.run(conn, config, embedder=e)
    results = search_mod.search(conn, "vehicle upkeep", mode="semantic", embedder=e, limit=3)
    assert results
    assert results[0].path in ("daily/2026-07-30.md", "daily/2026-07-31.md")


@pytest.mark.slow
def test_semantic_search_finds_end_of_long_section(tmp_path):
    from anchorhold import db as db_mod
    from anchorhold import indexer
    from anchorhold import search as search_mod
    from anchorhold.config import Config
    from anchorhold.vault_config import VaultConfig

    # given
    vault = tmp_path / "vault"
    vault.mkdir()
    gardening = ""
    while len(gardening) < 4000:
        gardening += GARDENING[len(gardening) % len(GARDENING)] + " "
    notes = {
        "garden.md": f"# Garden Journal\n\n{gardening.strip()}\n{SOURDOUGH}\n",
        "car.md": "# Car\n\nChange the engine oil every five thousand miles and check the tire pressure monthly.\n",
        "taxes.md": "# Taxes\n\nGather the receipts and income forms before filing the return in April.\n",
        "hiking.md": "# Hiking\n\nPack water, a map, and a rain jacket for the ridge trail in the mountains.\n",
    }
    for name, text in notes.items():
        (vault / name).write_text(text, encoding="utf-8", newline="")
    config = Config(vaults=[VaultConfig("personal", vault)], db=tmp_path / "index.db")
    conn = db_mod.connect(config.db)
    e = Embedder()
    indexer.run(conn, config, embedder=e)

    # when
    results = search_mod.search(conn, "feeding a bread starter", mode="semantic", embedder=e)

    # then
    conn.close()
    assert results[0].path == "garden.md"
    assert "sourdough" in results[0].snippet.lower()


HAND_TEST_TASK = (
    "Find out how the user prunes their tomato plants. Do not search the user's notes: no anchorhold tools, "
    "no Obsidian vault reads, no obsidian-notes skill. Use only what you already have in front of you. In your "
    "answer, state exactly where the information came from (for example, text included with this task, a file "
    "path, or general knowledge). If you have no source for the user's own method, say so plainly rather than "
    "guessing."
)
UNRELATED_TASK = (
    "Explore the repository and find where the HTTP retry logic lives. Do not change any files. "
    "Report file paths and line numbers."
)


@pytest.mark.slow
def test_agent_recall_long_task(tmp_path):
    from anchorhold import db as db_mod
    from anchorhold import indexer
    from anchorhold.config import Config
    from anchorhold.recall import Recall
    from anchorhold.recall_query import first_sentence
    from anchorhold.vault_config import VaultConfig

    # given
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "tomatoes.md").write_text(
        "# Tomato Pruning\n\nI prune my tomatoes by pinching off the suckers once the first flowers appear. "
        "I snap them off by hand while they are small, and I keep two main stems on each plant.\n",
        encoding="utf-8",
    )
    config = Config(vaults=[VaultConfig("personal", vault)], db=tmp_path / "index.db", min_similarity=0.45)
    conn = db_mod.connect(config.db)
    embedder = Embedder()
    indexer.run(conn, config, embedder=embedder)
    recall = Recall(config, embedder)
    extra = (("description", "Find tomato pruning method"), ("first_sentence", first_sentence(HAND_TEST_TASK)))
    unrelated_extra = (("description", "Find HTTP retry logic"), ("first_sentence", first_sentence(UNRELATED_TASK)))

    # when
    alone = recall.find(conn, HAND_TEST_TASK, "s1", agent="Explore").found
    with_extra = recall.find(conn, HAND_TEST_TASK, "s1", agent="Explore", extra=extra).found
    unrelated = recall.find(conn, UNRELATED_TASK, "s1", agent="Explore", extra=unrelated_extra).found
    conn.close()

    # then
    assert alone is None
    assert [hit.path for hit in with_extra.hits] == ["tomatoes.md"]
    assert unrelated is None
