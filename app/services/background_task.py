from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisTask
from app.db.session import SessionFactory
from app.core.config import get_settings
from app.github.client import GitHubClient
from app.github.ingestion import GitHubIngestionService
from app.github.parser import parse_github_issue_url


class BackgroundTaskRunner:
    """Run task orchestration outside the request lifecycle."""

    def __init__(
        self,
        github_client_factory: Callable[[], GitHubClient] | None = None,
    ) -> None:
        self.github_client_factory = github_client_factory or self._default_client_factory

    @staticmethod
    def _default_client_factory() -> GitHubClient:
        return GitHubClient(token=get_settings().github_token)

    async def run(self, task_id: str) -> None:
        async with SessionFactory() as session:
            # Release the claim lock at commit, before any GitHub request.
            task = await session.get(AnalysisTask, task_id, with_for_update=True)
            if task is None or task.status != "PENDING":
                return

            now = datetime.now(timezone.utc)
            if not task.input_url:
                task.status = "COMPLETED"
                task.current_step = "completed"
                task.completed_at = now
                task.updated_at = now
                await session.commit()
                return

            task.status = "RUNNING"
            task.current_step = "github_collection"
            task.started_at = now
            task.updated_at = now
            await session.commit()

            try:
                await self.collect_github_data(task, session)
            except Exception as exc:
                await session.rollback()
                task = await session.get(AnalysisTask, task_id, with_for_update=True)
                if task is None or task.status != "RUNNING":
                    return
                task.status = "FAILED"
                task.current_step = "failed"
                if isinstance(exc, SQLAlchemyError):
                    task.error_message = "采集数据写入失败，请检查数据库后重试"
                elif isinstance(exc, TimeoutError):
                    task.error_message = "GitHub 采集超时，请重试"
                else:
                    task.error_message = str(exc)[:2000] or "GitHub 采集失败"
                task.completed_at = task.updated_at = datetime.now(timezone.utc)
                await session.commit()

    async def collect_github_data(
        self,
        task: AnalysisTask,
        session: AsyncSession,
    ) -> None:
        """Fetch and persist the GitHub data for this task."""
        issue_ref = parse_github_issue_url(task.input_url)

        async with self.github_client_factory() as github_client:
            issue = await GitHubIngestionService(
                github_client=github_client,
                session=session,
            ).ingest_issue(issue_ref)

        task.repository_id = issue.repository_id
        task.issue_id = issue.id
        task.status = "COMPLETED"
        task.current_step = "completed"
        task.completed_at = datetime.now(timezone.utc)
        task.updated_at = datetime.now(timezone.utc)
        await session.commit()
