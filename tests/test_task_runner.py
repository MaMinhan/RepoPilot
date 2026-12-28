from datetime import datetime, timezone

import pytest

from app.db.models import AnalysisTask
from app.db.session import SessionFactory
from app.github.errors import GitHubAPIError
from app.github.parser import GitHubIssueRef
from app.github.schemas import GitHubIssue, GitHubRepository
from app.services.task_runner import TaskRunner


class FakeClient:
    def __init__(self, issue: GitHubIssue | None = None, error: Exception | None = None) -> None:
        self.issue = issue
        self.error = error

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get_issue(self, _: GitHubIssueRef) -> GitHubIssue:
        if self.error:
            raise self.error
        assert self.issue is not None
        return self.issue

    async def get_issue_comments(self, _: GitHubIssueRef) -> list:
        if self.error:
            raise self.error
        return []

    async def get_repository(self, _: GitHubIssueRef) -> GitHubRepository:
        return GitHubRepository(
            github_id=920000,
            default_branch="main",
            description="Runner test repository",
            raw_payload={"id": 920000},
        )


def runner_issue() -> GitHubIssue:
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return GitHubIssue(
        github_id=920001,
        number=9201,
        title="Runner test issue",
        body="Issue body",
        state="open",
        author="reporter",
        labels=[],
        is_pull_request=False,
        html_url="https://github.com/runner-test-owner/runner-test-repo/issues/9201",
        created_at=timestamp,
        updated_at=timestamp,
        closed_at=None,
        raw_payload={"repository": {"id": 920000}},
    )


async def create_task(session) -> AnalysisTask:
    now = datetime.now(timezone.utc)
    task = AnalysisTask(
        input_url="https://github.com/runner-test-owner/runner-test-repo/issues/9201",
        owner="runner-test-owner",
        repository_name="runner-test-repo",
        issue_number=9201,
        status="PENDING",
        requested_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


@pytest.mark.asyncio
async def test_task_runner_ingests_issue_and_marks_completed() -> None:
    async with SessionFactory() as session:
        task = await create_task(session)
        runner = TaskRunner(session, github_client_factory=lambda: FakeClient(issue=runner_issue()))

        result = await runner.run(task.id)

        assert result is not None
        assert result.status == "COMPLETED"
        assert result.current_step == "completed"
        assert result.repository_id is not None
        assert result.issue_id is not None
        assert result.completed_at is not None


@pytest.mark.asyncio
async def test_task_runner_marks_failed_on_github_error() -> None:
    async with SessionFactory() as session:
        task = await create_task(session)
        runner = TaskRunner(
            session,
            github_client_factory=lambda: FakeClient(error=GitHubAPIError("GitHub unavailable")),
        )

        result = await runner.run(task.id)

        assert result is not None
        assert result.status == "FAILED"
        assert result.current_step == "failed"
        assert result.error_message == "GitHub unavailable"
