from anchorhold import chunker


def test_heading_paths_nest():
    text = "# Setup\nintro\n## Docker\nbody\n### Volumes\ndeep\n## Networking\nnet"
    chunks = chunker.chunk(text)
    paths = [c.heading_path for c in chunks]
    assert paths == ["Setup", "Setup > Docker", "Setup > Docker > Volumes", "Setup > Networking"]
    assert chunks[2].text == "deep"


def test_no_headings_single_chunk():
    chunks = chunker.chunk("just some text\nacross lines")
    assert len(chunks) == 1
    assert chunks[0].heading_path == ""
    assert "across lines" in chunks[0].text


def test_hash_in_code_fence_not_a_heading():
    text = "# Real\n```bash\n# not a heading\necho hi\n```\ntail"
    chunks = chunker.chunk(text)
    assert len(chunks) == 1
    assert "# not a heading" in chunks[0].text


def test_tilde_fence():
    text = "# H\n~~~\n# nope\n~~~\nafter"
    chunks = chunker.chunk(text)
    assert len(chunks) == 1


def test_frontmatter_stripped():
    text = "---\ntags: [a]\n---\n# Title\nbody"
    chunks = chunker.chunk(text)
    assert all("tags:" not in c.text for c in chunks)
    assert chunks[0].heading_path == "Title"


def test_preamble_before_first_heading():
    chunks = chunker.chunk("preamble text\n\n# First\nbody")
    assert chunks[0].heading_path == ""
    assert "preamble" in chunks[0].text
    assert chunks[1].heading_path == "First"


def test_large_section_splits():
    body = "\n\n".join(f"paragraph {i} " + "x" * 300 for i in range(20))
    chunks = chunker.chunk(f"# Big\n{body}")
    assert len(chunks) > 1
    assert all(c.heading_path == "Big" for c in chunks)
    assert all(len(c.text) <= chunker.MAX_CHUNK_CHARS + chunker.OVERLAP_CHARS + 2 for c in chunks)
    seqs = [c.seq for c in chunks]
    assert seqs == list(range(len(chunks)))


def test_empty_note():
    chunks = chunker.chunk("")
    assert len(chunks) == 1
