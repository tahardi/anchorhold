import random
import string

import pytest

from anchorhold import chunker

BODY_CHARS = 5000


def _words() -> list[str]:
    words: list[str] = []
    while sum(len(w) + 1 for w in words) < BODY_CHARS:
        words.append(f"w{len(words):04d}")
    return words


def _sentences(words: list[str], ends: str = ".") -> list[str]:
    return [" ".join(words[i : i + 12]) + ends[(i // 12) % len(ends)] for i in range(0, len(words), 12)]


def _paragraphs() -> str:
    sentences = _sentences(_words())
    return "\n\n".join("\n".join(sentences[i : i + 5]) for i in range(0, len(sentences), 5))


def _table_rows() -> str:
    words = _words()
    return "\n".join("| " + " | ".join(words[i : i + 4]) + " |" for i in range(0, len(words), 4))


def _unbroken() -> str:
    rng = random.Random(0)
    return "".join(rng.choice(string.ascii_letters) for _ in range(BODY_CHARS))


@pytest.mark.parametrize(
    "body, ends, after, want_chunks",
    [
        pytest.param(_paragraphs(), ".", "\n\n", None, id="paragraphs"),
        pytest.param(" ".join(_sentences(_words())), ".", " ", None, id="one-paragraph-of-sentences"),
        pytest.param(" ".join(_sentences(_words(), ".?!")), ".?!", " ", None, id="questions-and-exclamations"),
        pytest.param(_table_rows(), "|", "\n", None, id="table-rows-without-blank-lines"),
        pytest.param(" ".join(_words()), None, " ", None, id="one-line-of-words"),
        pytest.param(_unbroken(), None, None, None, id="unbroken-string"),
        pytest.param(_unbroken()[: chunker.MAX_CHUNK_CHARS], None, None, 1, id="exactly-at-limit"),
        pytest.param(_unbroken()[: chunker.MAX_CHUNK_CHARS + 1], None, None, 2, id="one-over-limit"),
    ],
)
def test_chunk_fits_limit(
    body: str,
    ends: str | None,
    after: str | None,
    want_chunks: int | None,
) -> None:
    # given
    text = f"# Long\n{body}"

    # when
    chunks = chunker.chunk(text)

    # then
    assert len(chunks) == want_chunks if want_chunks else len(chunks) > 1
    assert all(len(c.text) <= chunker.MAX_CHUNK_CHARS for c in chunks)
    if " " in body:
        found = {w for c in chunks for w in c.text.split()}
        assert set(body.split()) <= found
        for prev, cur in zip(chunks, chunks[1:], strict=False):
            assert cur.text.split()[0] in prev.text[-chunker.OVERLAP_CHARS :].split()
    else:
        covered = [False] * len(body)
        for c in chunks:
            start = body.find(c.text)
            assert start >= 0
            covered[start : start + len(c.text)] = [True] * len(c.text)
        assert all(covered)
    if ends:
        assert all(c.text[-1] in ends for c in chunks)
    if after:
        for c in chunks[:-1]:
            end = body.find(c.text) + len(c.text)
            assert body[end : end + len(after)] == after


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


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("# A\n```\n# B\nnever closed\n", id="fence-never-closed"),
        pytest.param("# A\n````\n```\n# B\n```\n````\n", id="longer-fence-contains-shorter"),
    ],
)
def test_sections_fence_hides_heading(text: str) -> None:
    # given

    # when
    result = chunker.sections(text)

    # then
    assert [s[0] for s in result] == ["A"]
