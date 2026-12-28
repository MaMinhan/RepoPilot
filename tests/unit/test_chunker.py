import pytest

from app.rag.chunker import clean_text, split_text


def test_clean_text_normalizes_line_endings_and_blank_lines() -> None:
    assert clean_text(" a\r\n\r\n\r\n b \t c ") == "a\n\n b \t c"


def test_clean_text_preserves_code_indentation() -> None:
    assert clean_text("```python\n    await client.aclose()\n```").splitlines()[1].startswith("    ")


def test_split_text_preserves_order_and_overlap() -> None:
    chunks = split_text("abcdefghij", chunk_size=6, chunk_overlap=2)
    assert [chunk.content for chunk in chunks] == ["abcdef", "efghij"]
    assert [chunk.index for chunk in chunks] == [0, 1]
    assert all(chunk.token_count > 0 for chunk in chunks)


def test_split_text_prefers_paragraph_boundaries_before_words() -> None:
    text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
    chunks = split_text(text, chunk_size=28, chunk_overlap=5)

    assert chunks[0].content.startswith("First paragraph.")
    assert "Second paragraph." in chunks[1].content
    assert chunks[-1].content.endswith("Third paragraph.")


def test_split_text_handles_long_code_like_line_without_recursing_forever() -> None:
    chunks = split_text("x" * 2500 + "\n", chunk_size=100, chunk_overlap=10)

    assert chunks
    assert all(len(chunk.content) <= 100 for chunk in chunks)


@pytest.mark.parametrize(
    ("chunk_size", "chunk_overlap"),
    [(0, 0), (5, 5), (5, 6), (5, -1)],
)
def test_split_text_rejects_invalid_boundaries(chunk_size: int, chunk_overlap: int) -> None:
    with pytest.raises(ValueError):
        split_text("text", chunk_size=chunk_size, chunk_overlap=chunk_overlap)
