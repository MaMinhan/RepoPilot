"""Snapshot the current split in the same transaction as its replacement."""
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ArchivedChunk, Document, DocumentChunk


async def archive_chunks(session: AsyncSession, document_id: int) -> None:
    # Call before mutating the document so that provenance matches the old text.
    columns = [
        DocumentChunk.id, Document.repository_id, Document.source_type, Document.source_url,
        DocumentChunk.content, Document.content_hash, DocumentChunk.chunk_index,
        Document.commit_sha, Document.file_path, Document.raw_metadata,
    ]
    rows = select(*columns).join_from(DocumentChunk, Document).where(
        DocumentChunk.document_id == document_id
    )
    await session.execute(insert(ArchivedChunk).from_select([c.key for c in columns], rows))
