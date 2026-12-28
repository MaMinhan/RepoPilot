import math
import re
from collections.abc import Sequence

from app.db.models import DocumentChunk


class BM25Retriever:
    """Small in-process BM25 retriever for the MVP document collection."""

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def retrieve(
        self,
        query: str,
        chunks: Sequence[DocumentChunk],
        *,
        top_k: int,
    ) -> dict[int, float]:
        if not chunks or top_k <= 0:
            return {}
        query_terms = _tokenize(query)
        if not query_terms:
            return {}

        documents = [_tokenize(chunk.content) for chunk in chunks]
        average_length = sum(len(document) for document in documents) / len(documents)
        document_frequency: dict[str, int] = {}
        for document in documents:
            for term in set(document):
                document_frequency[term] = document_frequency.get(term, 0) + 1

        scores: list[tuple[int, float]] = []
        for index, document in enumerate(documents):
            term_frequency: dict[str, int] = {}
            for term in document:
                term_frequency[term] = term_frequency.get(term, 0) + 1
            score = 0.0
            for term in query_terms:
                frequency = term_frequency.get(term, 0)
                if not frequency:
                    continue
                idf = math.log(
                    1 + (len(documents) - document_frequency.get(term, 0) + 0.5)
                    / (document_frequency.get(term, 0) + 0.5)
                )
                denominator = frequency + self.k1 * (
                    1 - self.b + self.b * len(document) / max(average_length, 1)
                )
                score += idf * (frequency * (self.k1 + 1)) / denominator
            if score > 0:
                scores.append((chunks[index].id, score))

        scores.sort(key=lambda item: item[1], reverse=True)
        return dict(scores[:top_k])


def _tokenize(text: str) -> list[str]:
    return [token.lower() for token in re.findall(r"\w+", text, flags=re.UNICODE)]
