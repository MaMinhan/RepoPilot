from types import SimpleNamespace

from app.rag.bm25 import BM25Retriever


def test_bm25_prefers_keyword_matching_chunk() -> None:
    chunks = [
        SimpleNamespace(id=1, content="database timeout and retry"),
        SimpleNamespace(id=2, content="connection pool leak after cancellation"),
    ]

    scores = BM25Retriever().retrieve("connection leak", chunks, top_k=2)

    assert list(scores) == [2]
    assert scores[2] > 0
