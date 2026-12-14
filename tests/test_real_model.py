import pytest

from anchorhold.embedder import Embedder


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
