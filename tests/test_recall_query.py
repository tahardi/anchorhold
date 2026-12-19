from __future__ import annotations

import pytest

from anchorhold.recall_query import first_sentence, recall_query

LONG = "garden " * 20_000


@pytest.mark.parametrize(
    "prompt, want",
    [
        pytest.param("/card ANCR-3", None, id="command-with-one-word"),
        pytest.param("yes please", None, id="two-words"),
        pytest.param("prune tomato plants", "prune tomato plants", id="three-words"),
        pytest.param("/review\nthe survival analysis notes", "the survival analysis notes", id="command-then-newline"),
        pytest.param("/review the survival analysis notes", "the survival analysis notes", id="command-name-dropped"),
        pytest.param("/plugin:review the survival analysis notes", "the survival analysis notes", id="plugin-command"),
        pytest.param(
            "how do I prune the tomato plants?",
            "how do I prune the tomato plants?",
            id="plain-question-unchanged",
        ),
        pytest.param(
            "/etc/hosts is ignored by the browser",
            "/etc/hosts is ignored by the browser",
            id="path-is-not-a-command",
        ),
        pytest.param("  \n ", None, id="blank"),
        pytest.param(LONG, LONG[:1_000], id="long-prompt-keeps-first-1000-characters"),
    ],
)
def test_recall_query(prompt: str, want: str | None):
    # given
    text = prompt

    # when
    got = recall_query(text)

    # then
    assert got == want


@pytest.mark.parametrize(
    "text, want",
    [
        pytest.param(
            "Find out how the user prunes their tomato plants. Do not search the notes.",
            "Find out how the user prunes their tomato plants.",
            id="period",
        ),
        pytest.param("Which note covers compost? Then summarize it.", "Which note covers compost?", id="question-mark"),
        pytest.param("Stop now! Then wait.", "Stop now!", id="exclamation"),
        pytest.param("Version 1.2 is out. Read the notes.", "Version 1.2 is out.", id="period-inside-number"),
        pytest.param("no ending punctuation here", "no ending punctuation here", id="no-sentence-end"),
        pytest.param("  Prune tomatoes.\nThen water them.", "Prune tomatoes.", id="leading-space-and-newline"),
        pytest.param("Prune tomatoes.", "Prune tomatoes.", id="one-sentence"),
        pytest.param("  \n ", "", id="blank"),
    ],
)
def test_first_sentence(text: str, want: str):
    # given
    task = text

    # when
    got = first_sentence(task)

    # then
    assert got == want
