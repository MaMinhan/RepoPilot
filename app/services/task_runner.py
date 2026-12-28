from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import AnalysisTask
from app.github.client import GitHubClient
from app.github.ingestion import GitHubIngestionService
from app.github.parser import parse_github_issue_url


class TaskRunner:
    """Execute one analysis task's read-only GitHub ingestion phase."""

    def __init__(
        self,
        session: AsyncSession,
        github_client_factory: Callable[[], GitHubClient] | None = None,
    ) -> None:
        self.session = session
        self.github_client_factory = github_client_factory or self._default_client_factory

    @staticmethod
    def _default_client_factory() -> GitHubClient:
        return GitHubClient(token=get_settings().github_token)

    async def run(self, task_id: str) -> AnalysisTask | None:
        task = await self.session.get(AnalysisTask, task_id)
        if task is None:
            return None

        if task.status == "COMPLETED":
            return task

        now = datetime.now(timezone.utc)
        task.status = "RUNNING"
        task.current_step = "github_ingestion"
        task.error_message = None
        task.started_at = task.started_at or now
        task.updated_at = now
        await self.session.commit()

        try:
            issue_ref = parse_github_issue_url(task.input_url)
            async with self.github_client_factory() as github_client:
                issue = await GitHubIngestionService(
                    github_client=github_client,
                    session=self.session,
                ).ingest_issue(issue_ref)

            task = await self.session.get(AnalysisTask, task_id)
            if task is None:
                return None
            task.repository_id = issue.repository_id
            task.issue_id = issue.id
            task.status = "COMPLETED"
            task.current_step = "completed"
            task.completed_at = datetime.now(timezone.utc)
            task.updated_at = datetime.now(timezone.utc)
            await self.session.commit()
        except Exception as exc:
            await self.session.rollback()
            task = await self.session.get(AnalysisTask, task_id)
            if task is None:
                return None
            task.status = "FAILED"
            task.current_step = "failed"
            task.error_message = str(exc)[:2000]
            task.updated_at = datetime.now(timezone.utc)
            await self.session.commit()

        return task
