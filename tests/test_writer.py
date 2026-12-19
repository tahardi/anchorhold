import pytest

from anchorhold import indexer, writer
from anchorhold.config import Config
from anchorhold.vault_config import VaultConfig


def test_create_note(config, vault):
    res = writer.write_note(config, "inbox/idea.md", "# Idea\n\nBody.\n")
    assert res.created
    assert res.path == "inbox/idea.md"
    assert (vault / "inbox/idea.md").read_text() == "# Idea\n\nBody.\n"


def test_md_suffix_added(config, vault):
    res = writer.write_note(config, "quick-note", "hi")
    assert res.path == "quick-note.md"
    assert (vault / "quick-note.md").is_file()


def test_create_conflict(config):
    with pytest.raises(writer.WriteError, match="already exists"):
        writer.write_note(config, "recipes.md", "x")


def test_overwrite(config, vault):
    res = writer.write_note(config, "recipes.md", "# New\n", mode="overwrite")
    assert not res.created
    assert (vault / "recipes.md").read_text() == "# New\n"


def test_append(config, vault):
    orig = (vault / "recipes.md").read_text()
    writer.write_note(config, "recipes.md", "## Tea\n\nSteep 3 minutes.\n", mode="append")
    text = (vault / "recipes.md").read_text()
    assert text.startswith(orig)
    assert text.endswith("## Tea\n\nSteep 3 minutes.\n")


def test_append_adds_separating_newline(config, vault):
    (vault / "stub.md").write_text("no trailing newline")
    writer.write_note(config, "stub.md", "more", mode="append")
    assert (vault / "stub.md").read_text() == "no trailing newline\nmore"


def test_append_creates_missing(config):
    res = writer.write_note(config, "brand-new.md", "x", mode="append")
    assert res.created


def test_unknown_mode(config):
    with pytest.raises(writer.WriteError, match="unknown mode"):
        writer.write_note(config, "x.md", "x", mode="replace")


@pytest.fixture(params=[None, "shared"], ids=["default-vault", "shared-vault"])
def target(request, shared_config):
    return shared_config, request.param, shared_config.vault(request.param or "personal").path


def test_absolute_path_rejected(target, tmp_path):
    # given
    config, name, _ = target
    outside = tmp_path / "outside.md"

    # when
    with pytest.raises(writer.WriteError, match="absolute"):
        writer.write_note(config, str(outside), "x", vault=name)

    # then
    assert not outside.exists()


@pytest.mark.parametrize("bad", ["../outside.md", "a/../../outside.md", ".."])
def test_parent_traversal_rejected(target, bad: str):
    # given
    config, name, root = target

    # when
    with pytest.raises(writer.WriteError):
        writer.write_note(config, bad, "x", vault=name)

    # then
    assert not (root.parent / "outside.md").exists()


@pytest.mark.parametrize("bad", [".obsidian/snippet.md", "notes/.hidden.md"])
def test_hidden_rejected(target, bad: str):
    # given
    config, name, root = target

    # when
    with pytest.raises(writer.WriteError, match="hidden"):
        writer.write_note(config, bad, "x", vault=name)

    # then
    assert not (root / bad).exists()


def test_excluded_dir_rejected(target):
    # given
    config, name, root = target
    config.exclude.append("archive")

    # when
    with pytest.raises(writer.WriteError, match="excluded"):
        writer.write_note(config, "archive/old.md", "x", vault=name)

    # then
    assert not (root / "archive").exists()


def test_non_md_rejected(target):
    # given
    config, name, root = target

    # when
    with pytest.raises(writer.WriteError, match="only .md"):
        writer.write_note(config, "script.sh", "x", vault=name)

    # then
    assert not (root / "script.sh").exists()


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("~$plan.md", id="office-lock-file"),
        pytest.param("~$drafts/plan.md", id="office-lock-folder"),
        pytest.param("plan (Conflicted Copy 2026-12-01).md", id="conflicted-copy"),
    ],
)
def test_unindexed_name_rejected(target, bad: str):
    # given
    config, name, root = target

    # when
    with pytest.raises(writer.WriteError, match="not indexed"):
        writer.write_note(config, bad, "x", vault=name)

    # then
    assert not (root / bad).exists()


def test_link_inside_vault_rejected(target):
    # given
    config, name, root = target
    (root / "real").mkdir()
    try:
        (root / "alias").symlink_to(root / "real", target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")

    # when
    with pytest.raises(writer.WriteError, match="link"):
        writer.write_note(config, "alias/note.md", "x", vault=name)

    # then
    assert not (root / "real" / "note.md").exists()


def test_symlink_escape_rejected(target, tmp_path):
    # given
    config, name, root = target
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / "link").symlink_to(outside)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")

    # when
    with pytest.raises(writer.WriteError, match="symlink"):
        writer.write_note(config, "link/note.md", "x", vault=name)

    # then
    assert not (outside / "note.md").exists()


def test_directory_target_rejected(config, vault):
    (vault / "weird.md").mkdir()
    with pytest.raises(writer.WriteError, match="not a note"):
        writer.write_note(config, "weird.md", "x")


def test_empty_path_rejected(config):
    for bad in ("", "  ", "."):
        with pytest.raises(writer.WriteError, match="empty"):
            writer.write_note(config, bad, "x")


def test_missing_vault_rejected(config, vault):
    config.vaults = [VaultConfig("personal", vault / "does-not-exist")]
    with pytest.raises(writer.WriteError, match="vault not found"):
        writer.write_note(config, "x.md", "x")


def test_written_note_is_indexed(conn, config, embedder):
    indexer.run(conn, config, embedder=embedder)
    writer.write_note(config, "inbox/kv-cache.md", "# KV Cache\n\nNotes about caching.\n")
    stats = indexer.run(conn, config, embedder=embedder)
    assert stats.added == 1
    paths = {r["path"] for r in conn.execute("SELECT path FROM notes")}
    assert "inbox/kv-cache.md" in paths


def test_write_note_keeps_lf(config, vault):
    # given
    writer.write_note(config, "lf.md", "a\nb\n")

    # when
    writer.write_note(config, "lf.md", "c\n", mode="append")

    # then
    assert (vault / "lf.md").read_bytes() == b"a\nb\nc\n"


@pytest.mark.parametrize(
    "mode, content, expected",
    [
        pytest.param("create", "a\nb\n", b"a\nb\n", id="create-lf"),
        pytest.param("overwrite", "a\nb\n", b"a\nb\n", id="overwrite-lf"),
        pytest.param("create", "a\r\nb\n", b"a\r\nb\n", id="create-crlf-kept"),
    ],
)
def test_write_note_bytes_exact(config, mode, content, expected, vault):
    # given
    if mode == "overwrite":
        writer.write_note(config, "exact.md", "old\n")

    # when
    writer.write_note(config, "exact.md", content, mode=mode)

    # then
    assert (vault / "exact.md").read_bytes() == expected


def test_write_note_without_private_vault(config, vault):
    # given
    config.vaults = [VaultConfig("team", vault, shared=True)]

    # when
    with pytest.raises(writer.WriteError) as caught:
        writer.write_note(config, "x.md", "x")

    # then
    assert str(caught.value) == "no private vault configured; naming a shared vault is required"


@pytest.mark.parametrize(
    "vaults, vault, written, error",
    [
        pytest.param([("shared", True), ("personal", False)], None, "personal", None, id="default-private"),
        pytest.param([("personal", False), ("shared", True)], "shared", "shared", None, id="named-shared"),
        pytest.param([("shared", True)], None, None, "naming a shared vault is required", id="only-shared"),
        pytest.param([("personal", False)], "work", None, "no vault named: work", id="unknown"),
    ],
)
def test_write_note_vault(
    tmp_path,
    vaults: list[tuple[str, bool]],
    vault: str | None,
    written: str | None,
    error: str | None,
):
    # given
    for name, _ in vaults:
        (tmp_path / name).mkdir()
    config = Config(
        vaults=[VaultConfig(name, tmp_path / name, shared=shared) for name, shared in vaults],
        db=tmp_path / "index.db",
    )

    # when
    if error:
        with pytest.raises(writer.WriteError, match=error):
            writer.write_note(config, "inbox/idea.md", "# Idea\n\nbody\n", vault=vault)
        result = None
    else:
        result = writer.write_note(config, "inbox/idea.md", "# Idea\n\nbody\n", vault=vault)

    # then
    saved = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.md"))
    assert saved == ([f"{written}/inbox/idea.md"] if written else [])
    if result:
        assert result.vault == written
        assert b"\r" not in (tmp_path / written / "inbox/idea.md").read_bytes()
