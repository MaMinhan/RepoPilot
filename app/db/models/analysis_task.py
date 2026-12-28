from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class AnalysisTask(TimestampMixin, Base):
    __tablename__ = "analysis_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    diagnostic_input: Mapped[dict | None] = mapped_column(JSON)
    input_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    owner: Mapped[str | None] = mapped_column(String(255), nullable=True)
    repository_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issue_number: Mapped[int | None] = mapped_column(nullable=True)
    repository_id: Mapped[int | None] = mapped_column(
        ForeignKey("repositories.id", name="fk_analysis_tasks_repository_id")
    )
    issue_id: Mapped[int | None] = mapped_column(
        ForeignKey("issues.id", name="fk_analysis_tasks_issue_id")
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    current_step: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(String(2000))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    repository: Mapped["Repository | None"] = relationship()
    issue: Mapped["Issue | None"] = relationship()
