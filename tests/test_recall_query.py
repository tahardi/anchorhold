from __future__ import annotations

import pytest

from anchorhold.recall_query import recall_query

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
