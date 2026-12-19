import struct

import pytest

from anchorhold import db as db_mod
from anchorhold import indexer
from anchorhold import search as search_mod


@pytest.fixture
def indexed(conn, config, embedder):
    indexer.run(conn, config, embedder=embedder)
    return conn


def test_keyword_search_finds_note(indexed, embedder):
    results = search_mod.search(indexed, "sourdough proof", mode="keyword", embedder=embedder)
    assert results
    assert results[0].path == "recipes.md"
    assert results[0].sources == ["keyword"]


def test_keyword_title_boost(indexed, embedder):
    results = search_mod.search(indexed, "docker", mode="keyword", embedder=embedder)
    assert results[0].path == "projects/docker-setup.md"


def test_semantic_shared_vocab(indexed, embedder):
    if not db_mod.has_vec(indexed):
        pytest.skip("sqlite-vec unavailable")
    results = search_mod.search(indexed, "automobile insurance", mode="semantic", embedder=embedder)
    assert results
    assert results[0].path == "daily/2026-07-30.md"


def test_hybrid_merges_sources(indexed, embedder):
    if not db_mod.has_vec(indexed):
        pytest.skip("sqlite-vec unavailable")
    results = search_mod.search(indexed, "sourdough proof bake", mode="hybrid", embedder=embedder)
    assert results[0].path == "recipes.md"
    assert set(results[0].sources) == {"keyword", "semantic"}


def test_tag_filter(indexed, embedder):
    results = search_mod.search(indexed, "infra notes upgrades", mode="keyword", tags=["k8s"], embedder=embedder)
    assert results
    assert all(r.path == "projects/kubernetes-notes.md" for r in results)


def test_collapse_per_note(indexed, embedder):
    results = search_mod.search(indexed, "docker volumes installation", mode="keyword", embedder=embedder)
    paths = [r.path for r in results]
    assert len(paths) == len(set(paths))


def test_chunks_mode(indexed, embedder):
    results = search_mod.search(
        indexed, "docker volumes installation", mode="keyword", collapse=False, limit=20, embedder=embedder
    )
    docker_hits = [r for r in results if r.path == "projects/docker-setup.md"]
    assert len(docker_hits) > 1


def test_unicode_query(indexed, embedder):
    results = search_mod.search(indexed, "café résumé", mode="keyword", embedder=embedder)
    assert results
    assert results[0].path == "unicode-note.md"


def test_fts_query_injection_safe(indexed, embedder):
    # FTS5 operators in user input must not raise
    results = search_mod.search(indexed, 'docker AND "NEAR( OR *', mode="keyword", embedder=embedder)
    assert isinstance(results, list)


def test_empty_query(indexed, embedder):
    assert search_mod.search(indexed, "", mode="keyword", embedder=embedder) == []


def test_search_hit_carries_vm_tag(vm_note, conn, config, embedder):
    # given
    indexer.run(conn, config, embedder=embedder)

    # when
    results = search_mod.search(conn, "candidate", mode="keyword", embedder=embedder)

    # then
    assert results[0].path == vm_note
    assert results[0].heading_path == "Release Steps"
    assert "xena-vm" in results[0].tags


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize("vaults", [None, ["shared"], ["personal"]])
def test_search_vaults(conn, shared_config, embedder, mode: str, vaults: list[str] | None):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    allowed = set(vaults or ["personal", "shared"])

    # when
    results = search_mod.search(conn, "ideas", mode=mode, vaults=vaults, embedder=embedder)

    # then
    assert {r.vault for r in results} == allowed
    assert all(r.to_dict()["vault"] == r.vault for r in results)
    assert all((r.similarity is None) == ("semantic" not in r.sources) for r in results)


def test_search_similarity(conn, shared_config, embedder):
    # given
    indexer.run(conn, shared_config, embedder=embedder)
    query = "visit the lake"

    # when
    results = search_mod.search(conn, query, mode="semantic", collapse=False, embedder=embedder)

    # then
    wanted = embedder.embed_one(query)
    for r in results:
        blob = conn.execute("SELECT embedding FROM chunks_vec WHERE rowid=?", (r.chunk_id,)).fetchone()[0]
        stored = struct.unpack(f"{db_mod.EMBEDDING_DIM}f", blob)
        assert r.similarity == pytest.approx(sum(a * b for a, b in zip(wanted, stored, strict=True)), abs=1e-4)
    assert results[0].path == "plans.md"
    assert results[0].similarity > results[-1].similarity
