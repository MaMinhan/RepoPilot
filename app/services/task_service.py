from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisTask
from app.github.parser import GitHubIssueRef, parse_github_issue_url


class TaskService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_task(self, issue_url: str | None, diagnostic_input: dict | None = None) -> AnalysisTask:
        issue_ref = parse_github_issue_url(issue_url) if issue_url else None
        now = datetime.now(timezone.utc)
        task = AnalysisTask(
            input_url=issue_url.strip() if issue_url else None,
            diagnostic_input=diagnostic_input,
            owner=issue_ref.owner if issue_ref else None,
            repository_name=issue_ref.repository if issue_ref else None,
            issue_number=issue_ref.issue_number if issue_ref else None,
            status="PENDING" if (issue_ref or diagnostic_input) else "COMPLETED",
            requested_at=now,
            created_at=now,
            updated_at=now,
        )
        self.session.add(task)
        await self.session.commit()
        await self.session.refresh(task)
        return task

    async def get_task(self, task_id: str) -> AnalysisTask | None:
        return await self.session.scalar(
            select(AnalysisTask).where(AnalysisTask.id == task_id)
        )
