from datetime import datetime, timezone
from uuid import uuid4

import pytest
from qdrant_client import models

from app.db.models import Document, DocumentChunk, Repository
from app.db.session import SessionFactory
from app.rag.search import RAGSearchService


class FakeEmbeddingModel:
    async def embed_query(self, text: str) -> list[float]:
        assert text == "connection leak"
        return [0.1, 0.2]


class FakeVectorStore:
    def __init__(self) -> None:
        self.received_filter: models.Filter | None = None

    async def search(
        self,
        query_vector: list[float],
        *,
        limit: int = 20,
        query_filter: models.Filter | None = None,
    ) -> list[models.ScoredPoint]:
        assert query_vector == [0.1, 0.2]
        assert limit == 1
        self.received_filter = query_filter
        return [models.ScoredPoint(id="point-1", version=1, score=0.91, payload={})]


@pytest.mark.asyncio
async def test_search_returns_qdrant_score_and_postgres_content() -> None:
    now = datetime.now(timezone.utc)
    suffix = uuid4().hex[:8]
    async with SessionFactory() as session:
        repository = Repository(
            github_id=960000000 + int(suffix[:6], 16),
            owner=f"search-test-owner-{suffix}",
            name=f"search-test-repo-{suffix}",
            full_name=f"search-test-owner-{suffix}/search-test-repo-{suffix}",
            default_branch="main",
            created_at=now,
            updated_at=now,
        )
        session.add(repository)
        await session.flush()
        document = Document(
            repository_id=repository.id,
            source_type="issue",
            source_url="https://github.com/example/repo/issues/1",
            title="Connection leak",
            content="The complete source content",
            content_hash="a" * 64,
            fetched_at=now,
            created_at=now,
            updated_at=now,
        )
        document.chunks.append(
            DocumentChunk(
                chunk_index=0,
                content="Relevant connection leak evidence",
                token_count=5,
                qdrant_point_id="point-1",
                embedding_model="fake-embedding",
                chunk_metadata={"source_type": "issue"},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(document)
        await session.flush()

        store = FakeVectorStore()
        rankings = {}
        results = await RAGSearchService(
            session, FakeEmbeddingModel(), store
        ).search("connection leak", top_k=1, repository_id=repository.id, rankings=rankings)

    assert len(results) == 1
    assert rankings == {method: [results[0].chunk_id] for method in ("bm25", "vector", "hybrid")}
    assert results[0].content == "Relevant connection leak evidence"
    assert results[0].score == 0.91
    assert results[0].source_url.endswith("/issues/1")
    assert store.received_filter is not None
