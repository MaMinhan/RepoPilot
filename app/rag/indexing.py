from datetime import datetime, timezone
import hashlib
from typing import Any, Protocol
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, DocumentChunk
from app.rag.archive import archive_chunks
from app.rag.chunker import split_text
from app.rag.embedding import EmbeddingModel


class VectorStore(Protocol):
    async def ensure_collection(self, *, vector_size: int) -> None: ...

    async def upsert(self, points: list[models.PointStruct]) -> None: ...


class DocumentIndexingService:
    def __init__(self, session: AsyncSession, embedding_model: EmbeddingModel, vector_store: VectorStore) -> None:
        self.session = session
        self.embedding_model = embedding_model
        self.vector_store = vector_store

    async def index_document(
        self,
        *,
        repository_id: int,
        source_type: str,
        source_url: str,
        content: str,
        title: str | None = None,
        file_path: str | None = None,
        raw_metadata: dict[str, Any] | None = None,
        force: bool = False,
    ) -> Document:
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        document = await self.session.scalar(
            select(Document).where(
                Document.repository_id == repository_id,
                Document.source_url == source_url,
            ).with_for_update().execution_options(populate_existing=True)
        )
        now = datetime.now(timezone.utc)
        if document is None:
            document = Document(
                repository_id=repository_id,
                source_type=source_type,
                source_url=source_url,
                title=title,
                file_path=file_path,
                content=content,
                content_hash=content_hash,
                fetched_at=now,
                raw_metadata=raw_metadata,
                created_at=now,
                updated_at=now,
            )
            self.session.add(document)
            await self.session.flush()
        elif document.content_hash != content_hash or force:
            await archive_chunks(self.session, document.id)
            document.source_type = source_type
            document.title = title
            document.file_path = file_path
            document.content = content
            document.content_hash = content_hash
            document.fetched_at = now
            document.raw_metadata = raw_metadata
            document.updated_at = now
            await self.session.execute(
                DocumentChunk.__table__.delete().where(DocumentChunk.document_id == document.id)
            )
            await self.session.flush()
        else:
            return document

        chunks = split_text(content)
        vectors = await self.embedding_model.embed_documents([chunk.content for chunk in chunks])
        if len(vectors) != len(chunks):
            raise ValueError("Embedding count does not match chunk count")
        if not vectors:
            await self.session.commit()
            await self.session.refresh(document)
            return document

        await self.vector_store.ensure_collection(vector_size=len(vectors[0]))
        points: list[models.PointStruct] = []
        for chunk, vector in zip(chunks, vectors, strict=True):
            point_id = str(uuid5(NAMESPACE_URL, f"repilot:document:{document.id}:chunk:{chunk.index}"))
            metadata = {
                "document_id": document.id,
                "repository_id": repository_id,
                "source_type": source_type,
                "source_url": source_url,
                "chunk_index": chunk.index,
            }
            db_chunk = DocumentChunk(
                document_id=document.id,
                chunk_index=chunk.index,
                content=chunk.content,
                token_count=chunk.token_count,
                qdrant_point_id=point_id,
                embedding_model=self.embedding_model.model_name,
                chunk_metadata=metadata,
                created_at=now,
                updated_at=now,
            )
            self.session.add(db_chunk)
            points.append(models.PointStruct(id=point_id, vector=vector, payload=metadata))

        await self.vector_store.upsert(points)
        await self.session.commit()
        await self.session.refresh(document)
        return document
