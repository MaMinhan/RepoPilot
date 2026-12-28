from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.v1.knowledge import KnowledgeSyncRequest, sync_knowledge_base
from app.db.models import ArchivedChunk, Document, DocumentChunk, Repository
from app.db.session import SessionFactory
from app.mcp_server import read_evidence
from app.rag.search import retrieve_analysis_evidence


def proposal():
    return KnowledgeSyncRequest(
        package=f"sample-{uuid4().hex}", version="1",
        documents=[dict(source_url="https://example.org/docs",
                        content="PoolTimeout means the connection pool wait timed out.")],
    )


@pytest.mark.asyncio
async def test_identical_sync_preserves_cited_chunk_and_changed_text_replaces_it():
    request = proposal()
    async with SessionFactory() as session:
        first = await sync_knowledge_base(request, session)
        hits = await retrieve_analysis_evidence(session, "PoolTimeout", package=request.package, version="1")
        assert len(hits) == 1
        anchor = f"chunk-{hits[0].chunk_id}"
        original = await read_evidence(anchor)
        assert original["lines"] == [request.documents[0].content]
        request.documents[0].title = "Updated title"
        assert await sync_knowledge_base(request, session) == first
        assert await read_evidence(anchor) == original
        assert (await session.get(Document, hits[0].document_id)).title == "Updated title"
        request.documents[0].content = "ReadTimeout occurs while waiting for incoming data."
        await sync_knowledge_base(request, session)
        assert await read_evidence(anchor) == original
        assert not await retrieve_analysis_evidence(session, "PoolTimeout", package=request.package)
        updated = await retrieve_analysis_evidence(session, "ReadTimeout", package=request.package)
        assert updated[0].content == request.documents[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize("ordinary_repo", [True, False])
async def test_unscoped_read_only_allows_knowledge_documents(ordinary_repo):
    request = proposal()
    async with SessionFactory() as session:
        await sync_knowledge_base(request, session)
        repo = await session.scalar(select(Repository).where(Repository.name == request.package))
        doc = await session.scalar(select(Document).where(Document.repository_id == repo.id))
        chunk = await session.scalar(select(DocumentChunk).where(DocumentChunk.document_id == doc.id))
        if ordinary_repo:
            repo.owner = "ordinary"
            repo.full_name = f"ordinary/{repo.name}"
        else:
            doc.source_type = "issue"
        await session.commit()
        anchor = f"chunk-{chunk.id}"
        assert (await read_evidence(anchor, repo.id))["lines"] == [chunk.content]
        with pytest.raises(ValueError, match="not found"):
            await read_evidence(anchor, repo.id + 1)
        with pytest.raises(ValueError, match="not found"):
            await read_evidence(anchor)


@pytest.mark.asyncio
async def test_same_url_new_version_does_not_relabel_old_evidence():
    request = proposal()
    async with SessionFactory() as session:
        await sync_knowledge_base(request, session)
        old = await retrieve_analysis_evidence(session, "PoolTimeout", package=request.package, version="1")
        request.version = "2"
        await sync_knowledge_base(request, session)
        new = await retrieve_analysis_evidence(session, "PoolTimeout", package=request.package, version="2")
        assert old[0].chunk_id != new[0].chunk_id
        archived = await session.get(ArchivedChunk, old[0].chunk_id)
        assert archived.raw_metadata == {"package": request.package, "version": "1"}
        assert (await read_evidence(f"chunk-{old[0].chunk_id}"))["lines"] == [old[0].content]
        assert not await retrieve_analysis_evidence(session, "PoolTimeout", package=request.package, version="1")


@pytest.mark.asyncio
async def test_chinese_queries_rank_matching_english_sources():
    request = proposal()
    request.documents = [
        request.documents[0].model_copy(update={"source_url": f"https://example.org/{i}", "content": text})
        for i, text in enumerate([
            "Timed out waiting to acquire a connection from the pool.",
            "Timed out while receiving data from the host.",
            "Too many redirects.",
            "Failed to establish a proxy connection.",
        ])
    ]
    async with SessionFactory() as session:
        await sync_knowledge_base(request, session)
        for i, query in enumerate(["连接池一直拿不到空闲连接", "接收数据超时", "重定向次数太多", "代理连接失败"]):
            hits = await retrieve_analysis_evidence(session, query, package=request.package)
            assert hits and hits[0].content == request.documents[i].content
        assert not await retrieve_analysis_evidence(session, "完全无关", package=request.package)


@pytest.mark.asyncio
async def test_archive_and_replacement_rollback_together(monkeypatch):
    request = proposal()
    async with SessionFactory() as session:
        await sync_knowledge_base(request, session)
        hit, = await retrieve_analysis_evidence(session, "PoolTimeout", package=request.package)
        request.documents[0].content = "Replacement"

        async def fail_commit():
            await session.flush()
            assert await session.get(ArchivedChunk, hit.chunk_id)
            raise RuntimeError("test failure")

        monkeypatch.setattr(session, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="test failure"):
            await sync_knowledge_base(request, session)
        await session.rollback()
        assert await session.get(ArchivedChunk, hit.chunk_id) is None
        assert (await read_evidence(f"chunk-{hit.chunk_id}"))["lines"] == [hit.content]
