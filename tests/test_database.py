from datetime import datetime, timezone

import pytest

from app.db.models import Issue, IssueComment, Repository
from app.db.session import SessionFactory


@pytest.mark.asyncio
async def test_repository_issue_comment_relationship() -> None:
    now = datetime.now(timezone.utc)

    async with SessionFactory() as session:
        repository = Repository(
            github_id=987654321,
            owner="database-test-owner",
            name="database-test-repo",
            full_name="database-test-owner/database-test-repo",
            default_branch="main",
            created_at=now,
            updated_at=now,
        )
        issue = Issue(
            github_issue_id=987654322,
            number=1,
            title="Example issue",
            body="Example body",
            state="open",
            author="example-user",
            labels=[],
            is_pull_request=False,
            html_url="https://github.com/database-test-owner/database-test-repo/issues/1",
            github_created_at=now,
            github_updated_at=now,
            created_at=now,
            updated_at=now,
        )
        issue.comments.append(
            IssueComment(
                github_comment_id=987654323,
                author="maintainer",
                body="Example comment",
                html_url="https://github.com/database-test-owner/database-test-repo/issues/1#issuecomment-1",
                github_created_at=now,
                github_updated_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        repository.issues.append(issue)
        session.add(repository)
        await session.flush()

        assert issue.repository is repository
        assert len(repository.issues) == 1
        assert len(issue.comments) == 1
        assert issue.comments[0].issue is issue

        await session.rollback()
