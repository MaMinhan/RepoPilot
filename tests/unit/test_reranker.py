from app.rag.reranker import LexicalReranker
from app.schemas.rag import SearchResult


def _result(content: str, score: float, chunk_id: int) -> SearchResult:
    return SearchResult(
        content=content,
        score=score,
        source_url="https://example.test/issue/1",
        document_id=1,
        chunk_id=chunk_id,
        chunk_index=chunk_id,
    )


def test_lexical_reranker_returns_top_n_and_preserves_vector_score() -> None:
    results = LexicalReranker().rerank(
        "connection leak",
        [
            _result("unrelated timeout behavior", 0.90, 1),
            _result("the connection leak occurs after cancellation", 0.75, 2),
        ],
        top_n=1,
    )

    assert len(results) == 1
    assert results[0].chunk_id == 2
    assert results[0].score == 0.75
    assert results[0].rerank_score is not None


def test_cross_encoder_posts_query_and_documents() -> None:
    import asyncio
    import json

    import httpx

    from app.rag.reranker import DashScopeCrossEncoder

    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"results": [{"index": 1, "relevance_score": 0.95}]},
        )

    async def run() -> list[SearchResult]:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        reranker = DashScopeCrossEncoder(
            base_url="https://rerank.test/compatible-api/v1",
            api_key="test-key",
            client=client,
        )
        try:
            return await reranker.rerank(
                "connection leak",
                [_result("other", 0.5, 1), _result("connection leak", 0.5, 2)],
                top_n=1,
            )
        finally:
            await client.aclose()

    results = asyncio.run(run())
    assert results[0].chunk_id == 2
    assert results[0].rerank_score == 0.95
    assert seen["body"] == {
        "model": "qwen3-rerank",
        "query": "connection leak",
        "documents": ["other", "connection leak"],
        "top_n": 1,
        "return_documents": False,
    }
