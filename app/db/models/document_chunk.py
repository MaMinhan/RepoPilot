from typing import Any

from sqlalchemy import ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class DocumentChunk(TimestampMixin, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None]
    qdrant_point_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    embedding_model: Mapped[str] = mapped_column(String(255), nullable=False)
    chunk_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON)

    document: Mapped["Document"] = relationship(back_populates="chunks")
