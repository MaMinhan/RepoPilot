import httpx
import pytest
import json

from app.rag.embedding import EmbeddingError, OpenAICompatibleEmbeddingModel


@pytest.mark.asyncio
async def test_embedding_client_posts_openai_compatible_request() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.2, 0.3]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    model = OpenAICompatibleEmbeddingModel(
        base_url="https://embedding.test/v1",
        api_key="test-key",
        model_name="text-embedding-v3",
        dimensions=2,
        client=client,
    )
    try:
        vectors = await model.embed_documents(["first", "second"])
    finally:
        await client.aclose()

    assert vectors == [[0.1, 0.2], [0.2, 0.3]]
    assert seen["url"] == "https://embedding.test/v1/embeddings"
    assert seen["body"] == {
        "model": "text-embedding-v3",
        "input": ["first", "second"],
        "dimensions": 2,
    }


@pytest.mark.asyncio
async def test_embedding_client_rejects_mismatched_response() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"data": []}))
    )
    model = OpenAICompatibleEmbeddingModel(api_key="test-key", client=client)
    try:
        with pytest.raises(EmbeddingError, match="unexpected data length"):
            await model.embed_documents(["text"])
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_embedding_client_batches_inputs_in_groups_of_ten() -> None:
    batch_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content)
        batch_sizes.append(len(payload["input"]))
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [float(index)]}
                    for index, _ in enumerate(payload["input"])
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    model = OpenAICompatibleEmbeddingModel(api_key="test-key", client=client)
    try:
        vectors = await model.embed_documents([f"text-{index}" for index in range(25)])
    finally:
        await client.aclose()

    assert batch_sizes == [10, 10, 5]
    assert len(vectors) == 25
