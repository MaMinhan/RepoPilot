from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.db.models import Issue, IssueComment, Repository
from app.db.session import SessionFactory
from app.github.ingestion import GitHubIngestionService
from app.github.errors import GitHubPullRequestError
from app.github.parser import GitHubIssueRef
from app.github.schemas import GitHubComment, GitHubIssue, GitHubLabel, GitHubRepository


class FakeGitHubClient:
    def __init__(self, issue: GitHubIssue, comments: list[GitHubComment]) -> None:
        self.issue = issue
        self.comments = comments

    async def get_issue(self, _: GitHubIssueRef) -> GitHubIssue:
        return self.issue

    async def get_issue_comments(self, _: GitHubIssueRef) -> list[GitHubComment]:
        return self.comments

    async def get_repository(self, _: GitHubIssueRef) -> GitHubRepository:
        return GitHubRepository(
            github_id=910000,
            default_branch="main",
            description="Test repository",
            raw_payload={"id": 910000},
        )


def fake_issue() -> GitHubIssue:
    return GitHubIssue(
        github_id=910001,
        number=9101,
        title="Persist this issue",
        body="Issue body",
        state="open",
        author="reporter",
        labels=[GitHubLabel(name="bug", color="d73a4a")],
        is_pull_request=False,
        html_url="https://github.com/ingestion-test-owner/ingestion-test-repo/issues/9101",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        closed_at=None,
        raw_payload={"repository": {"id": 910000}},
    )


def fake_comment() -> GitHubComment:
    timestamp = datetime(2026, 1, 3, tzinfo=timezone.utc)
    return GitHubComment(
        github_id=910002,
        author="maintainer",
        body="Thanks for the report",
        html_url="https://github.com/ingestion-test-owner/ingestion-test-repo/issues/9101#comment",
        created_at=timestamp,
        updated_at=timestamp,
        raw_payload={"id": 910002},
    )


@pytest.mark.asyncio
async def test_ingest_issue_persists_repository_issue_and_comments_idempotently() -> None:
    issue_ref = GitHubIssueRef("ingestion-test-owner", "ingestion-test-repo", 9101)
    fake_client = FakeGitHubClient(fake_issue(), [fake_comment()])

    async with SessionFactory() as session:
        service = GitHubIngestionService(fake_client, session)

        persisted_issue = await service.ingest_issue(issue_ref)
        persisted_issue.title = "Changed locally before re-ingest"
        await session.commit()

        await service.ingest_issue(issue_ref)

        repository_count = await session.scalar(
            select(func.count())
            .select_from(Repository)
            .where(Repository.owner == "ingestion-test-owner")
        )
        issue_count = await session.scalar(
            select(func.count()).select_from(Issue).where(Issue.number == 9101)
        )
        comment_count = await session.scalar(
            select(func.count()).select_from(IssueComment).where(IssueComment.github_comment_id == 910002)
        )
        stored_issue = await session.scalar(
            select(Issue)
            .options(selectinload(Issue.comments))
            .where(Issue.number == 9101)
        )

    assert repository_count == 1
    assert issue_count == 1
    assert comment_count == 1
    assert stored_issue is not None
    assert stored_issue.title == "Persist this issue"
    assert stored_issue.comments[0].body == "Thanks for the report"


@pytest.mark.asyncio
async def test_ingest_issue_rejects_pull_requests() -> None:
    issue_ref = GitHubIssueRef("ingestion-test-owner", "ingestion-test-repo", 9202)
    pull_request = fake_issue().model_copy(update={"is_pull_request": True})

    async with SessionFactory() as session:
        service = GitHubIngestionService(
            FakeGitHubClient(pull_request, []),
            session,
        )

        with pytest.raises(GitHubPullRequestError):
            await service.ingest_issue(issue_ref)
