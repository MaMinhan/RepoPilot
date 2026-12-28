from dataclasses import dataclass
import re


@dataclass(frozen=True)
class TextChunk:
    index: int
    content: str
    token_count: int


def clean_text(text: str) -> str:
    """Normalize line endings and blank lines while preserving code indentation."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def split_text(
    text: str,
    *,
    chunk_size: int = 1200,
    chunk_overlap: int = 200,
) -> list[TextChunk]:
    """Split text recursively from larger semantic units to smaller ones.

    The separator order is paragraph, line, word, then character. This keeps
    the implementation dependency-free while following the same strategy as
    a RecursiveCharacterTextSplitter. The approximate token count is only
    metadata; it is not used for model limits.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be between 0 and chunk_size - 1")

    normalized = clean_text(text)
    if not normalized:
        return []

    raw_chunks = _recursive_split(normalized, chunk_size, chunk_overlap)
    return [
        TextChunk(
            index=index,
            content=content,
            token_count=max(1, len(content) // 4),
        )
        for index, content in enumerate(raw_chunks)
        if content
    ]


def _recursive_split(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    if len(text) <= chunk_size:
        return [text.strip()]

    for separator in ("\n\n", "\n", " "):
        if separator in text:
            pieces = text.split(separator)
            units = [piece for piece in pieces if piece]
            if len(units) <= 1:
                continue
            recursive_units: list[str] = []
            for index, unit in enumerate(units):
                if len(unit) > chunk_size:
                    recursive_units.extend(_recursive_split(unit, chunk_size, chunk_overlap))
                else:
                    recursive_units.append(unit)
                if index < len(units) - 1:
                    recursive_units[-1] += separator
            return _merge_with_overlap(recursive_units, chunk_size, chunk_overlap)

    # There is no useful separator left, so use a deterministic sliding window.
    step = chunk_size - chunk_overlap
    chunks: list[str] = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + chunk_size].strip())
        if start + chunk_size >= len(text):
            break
        start += step
    return chunks


def _merge_with_overlap(parts: list[str], chunk_size: int, chunk_overlap: int) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_length = 0
    for part in parts:
        if current and current_length + len(part) > chunk_size:
            chunks.append("".join(current).strip())
            while current and current_length > chunk_overlap:
                current_length -= len(current.pop(0))
        if current_length + len(part) <= chunk_size:
            current.append(part)
            current_length += len(part)
            continue
        # A single atomic unit can still exceed the limit after recursion.
        chunks.extend(_recursive_split(part, chunk_size, chunk_overlap))
        current = []
        current_length = 0
    if current:
        chunks.append("".join(current).strip())
    return chunks
