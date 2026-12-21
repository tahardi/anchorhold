import pytest

from anchorhold import markdown_text


@pytest.mark.parametrize(
    "text, expected",
    [
        pytest.param(
            "before\n```\n# Hidden\n```\nafter\n",
            "before\nafter",
            id="backtick-fence",
        ),
        pytest.param(
            "before\n~~~\n# Hidden\n~~~\nafter\n",
            "before\nafter",
            id="tilde-fence",
        ),
        pytest.param(
            "before\n```{r, echo=FALSE}\n# Load data\nx <- 1\n```\nafter\n",
            "before\nafter",
            id="fence-with-chunk-options",
        ),
        pytest.param(
            "before\n````\n```\n# Hidden\n```\n````\nafter\n",
            "before\nafter",
            id="longer-fence-contains-shorter",
        ),
        pytest.param(
            "before\n```\n# Hidden\nnever closed\n",
            "before",
            id="fence-never-closed",
        ),
        pytest.param(
            "# Title\n\nplain text\n",
            "# Title\n\nplain text",
            id="no-fence",
        ),
        pytest.param("", "", id="empty"),
        pytest.param(
            "a\r\n```\r\nb\r\n```\r\nc\r\n",
            "a\nc",
            id="crlf-line-endings",
        ),
        pytest.param(
            "    ```\n# Kept\n    ```\n",
            "    ```\n# Kept\n    ```",
            id="indented-marker-is-not-a-fence",
        ),
    ],
)
def test_outside_fences(text: str, expected: str) -> None:
    # given

    # when
    result = markdown_text.outside_fences(text)

    # then
    assert result == expected


@pytest.mark.parametrize(
    "lines, expected",
    [
        pytest.param(
            ["```", "x", "```", "y"],
            [True, True, True, False],
            id="fence-lines-are-flagged",
        ),
        pytest.param(
            ["````", "```", "x"],
            [True, True, True],
            id="shorter-marker-does-not-close",
        ),
        pytest.param(
            ["```", "~~~", "x"],
            [True, True, True],
            id="other-character-does-not-close",
        ),
        pytest.param(
            ["```", "````", "x"],
            [True, True, False],
            id="longer-marker-closes",
        ),
        pytest.param(["    ```", "x"], [False, False], id="four-space-indent"),
        pytest.param([], [], id="no-lines"),
    ],
)
def test_code_flags(lines: list[str], expected: list[bool]) -> None:
    # given

    # when
    result = markdown_text.code_flags(lines)

    # then
    assert result == expected
