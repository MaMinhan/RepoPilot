from datetime import datetime, timezone
from uuid import uuid4

import pytest
from qdrant_client import models

from app.db.models import Document, Repository
from app.db.session import SessionFactory
from app.rag.indexing import DocumentIndexingService


class FakeEmbeddingModel:
    model_name = "fake-embedding"

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[float(index + 1), float(len(text))] for index, text in enumerate(texts)]


class FakeVectorStore:
    def __init__(self) -> None:
        self.vector_size: int | None = None
        self.points: list[models.PointStruct] = []

    async def ensure_collection(self, *, vector_size: int) -> None:
        self.vector_size = vector_size

    async def upsert(self, points: list[models.PointStruct]) -> None:
        self.points.extend(points)


@pytest.mark.asyncio
async def test_document_indexing_persists_chunks_and_vectors() -> None:
    now = datetime.now(timezone.utc)
    suffix = uuid4().hex[:8]
    store = FakeVectorStore()
    async with SessionFactory() as session:
        repository = Repository(
            github_id=950000000 + int(suffix[:6], 16),
            owner=f"rag-test-owner-{suffix}",
            name=f"rag-test-repo-{suffix}",
            full_name=f"rag-test-owner-{suffix}/rag-test-repo-{suffix}",
            default_branch="main",
            created_at=now,
            updated_at=now,
        )
        session.add(repository)
        await session.flush()

        document = await DocumentIndexingService(
            session, FakeEmbeddingModel(), store
        ).index_document(
            repository_id=repository.id,
            source_type="issue",
            source_url="https://github.com/example/repo/issues/1",
            title="Test issue",
            content="A" * 1500,
        )
        await session.refresh(document, attribute_names=["chunks"])

    assert store.vector_size == 2
    assert len(store.points) == 2
    assert len(document.chunks) == 2
    assert document.chunks[0].qdrant_point_id == str(store.points[0].id)
    assert store.points[0].payload["source_type"] == "issue"


@pytest.mark.asyncio
async def test_reindex_keeps_old_citation_scoped_to_repository():
    from app.mcp_server import read_evidence

    now = datetime.now(timezone.utc)
    name = uuid4().hex
    async with SessionFactory() as session:
        repo = Repository(github_id=int(name[:14], 16), name=name, owner="example",
                          full_name=f"example/{name}", created_at=now, updated_at=now)
        session.add(repo)
        await session.flush()
        index = DocumentIndexingService(session, FakeEmbeddingModel(), FakeVectorStore())
        source = dict(repository_id=repo.id, source_type="issue", source_url=f"https://example.org/{name}")
        doc = await index.index_document(**source, content="Original title\nAn old line of evidence.")
        await session.refresh(doc, attribute_names=["chunks"])
        anchor = f"chunk-{doc.chunks[0].id}"
        await index.index_document(**source, content="Replacement")
        with pytest.raises(ValueError, match="not found"):
            await read_evidence(anchor)
        with pytest.raises(ValueError, match="not found"):
            await read_evidence(anchor, repo.id + 1)
        old = await read_evidence(anchor, repo.id, start_line=2)
        assert old["lines"] == ["An old line of evidence."]
        assert old["source_url"] == source["source_url"]
