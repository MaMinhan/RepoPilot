import hashlib
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
from app.db.models import Document, DocumentChunk, Repository
from app.rag.archive import archive_chunks
from app.rag.chunker import split_text

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class KnowledgeDocumentInput(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    source_type: Literal["doc", "release", "source"] = "doc"
    source_url: str = Field(min_length=1, max_length=1000)
    file_path: str | None = Field(default=None, max_length=1000)
    commit_sha: str | None = Field(default=None, max_length=100)
    content: str = Field(min_length=1)


class KnowledgeSyncRequest(BaseModel):
    package: str = Field(min_length=1, max_length=255)
    version: str = Field(min_length=1, max_length=255)
    documents: list[KnowledgeDocumentInput] = Field(min_length=1)


class KnowledgeSyncResponse(BaseModel):
    package: str
    version: str
    documents_indexed: int
    chunks_indexed: int


class KnowledgeStatsResponse(BaseModel):
    documents: int
    chunks: int


@router.post("/sync", response_model=KnowledgeSyncResponse)
async def sync_knowledge_base(
    payload: KnowledgeSyncRequest,
    session: AsyncSession = Depends(db_session),
) -> KnowledgeSyncResponse:
    """Sync external package documentation, release notes, and source code into the independent KB."""
    full_name = f"kb/{payload.package}"
    repo = await session.scalar(select(Repository).where(Repository.full_name == full_name))
    now = datetime.now(timezone.utc)
    if repo is None:
        deterministic_id = int(hashlib.sha256(full_name.encode()).hexdigest()[:12], 16)
        repo = Repository(
            github_id=deterministic_id,
            owner="kb",
            name=payload.package,
            full_name=full_name,
            default_branch="main",
            created_at=now,
            updated_at=now,
        )
        session.add(repo)
        await session.flush()

    docs_indexed = 0
    chunks_indexed = 0

    for item in payload.documents:
        docs_indexed += 1
        text_chunks = split_text(item.content)
        chunks_indexed += len(text_chunks)
        content_hash = hashlib.sha256(item.content.encode("utf-8")).hexdigest()
        doc = await session.scalar(
            select(Document).where(
                Document.repository_id == repo.id,
                Document.source_url == item.source_url,
            ).with_for_update().execution_options(populate_existing=True)
        )
        metadata = {"package": payload.package, "version": payload.version}
        if doc is None:
            doc = Document(
                repository_id=repo.id,
                source_type=item.source_type,
                title=item.title,
                source_url=item.source_url,
                file_path=item.file_path,
                commit_sha=item.commit_sha,
                content=item.content,
                content_hash=content_hash,
                fetched_at=now,
                raw_metadata=metadata,
                created_at=now,
                updated_at=now,
            )
            session.add(doc)
            await session.flush()
        else:
            same_source = (
                doc.raw_metadata == metadata
                and doc.source_type == item.source_type
                and doc.commit_sha == item.commit_sha
                and doc.file_path == item.file_path
            )
            # Preserve evidence IDs when the actual split is unchanged.
            existing_chunks = (
                await session.scalars(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == doc.id)
                    .order_by(DocumentChunk.chunk_index)
                )
            ).all()
            reuse = same_source and len(existing_chunks) == len(text_chunks) and all(
                old.chunk_index == new.index and old.content == new.content
                for old, new in zip(existing_chunks, text_chunks, strict=True)
            )
            if not reuse:
                await archive_chunks(session, doc.id)
            doc.source_type = item.source_type
            doc.title = item.title
            doc.file_path = item.file_path
            doc.commit_sha = item.commit_sha
            doc.content = item.content
            doc.content_hash = content_hash
            doc.fetched_at = now
            doc.raw_metadata = metadata
            doc.updated_at = now
            if reuse:
                continue
            for old_chunk in existing_chunks:
                await session.delete(old_chunk)
            await session.flush()

        for tc in text_chunks:
            chunk = DocumentChunk(
                document_id=doc.id,
                chunk_index=tc.index,
                content=tc.content,
                token_count=tc.token_count,
                qdrant_point_id=str(uuid4()),
                embedding_model="bm25",
                created_at=now,
                updated_at=now,
            )
            session.add(chunk)

    await session.commit()
    return KnowledgeSyncResponse(
        package=payload.package,
        version=payload.version,
        documents_indexed=docs_indexed,
        chunks_indexed=chunks_indexed,
    )


@router.get("/stats", response_model=KnowledgeStatsResponse)
async def knowledge_stats(
    session: AsyncSession = Depends(db_session),
) -> KnowledgeStatsResponse:
    docs = await session.scalar(select(func.count(Document.id))) or 0
    chunks = await session.scalar(select(func.count(DocumentChunk.id))) or 0
    return KnowledgeStatsResponse(documents=docs, chunks=chunks)
