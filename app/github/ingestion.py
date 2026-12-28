from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Issue, IssueComment, Repository
from app.github.client import GitHubClient
from app.github.errors import GitHubAPIError, GitHubPullRequestError
from app.github.parser import GitHubIssueRef
from app.github.schemas import GitHubComment, GitHubIssue, GitHubRepository


class GitHubIngestionService:
    """Fetch a GitHub Issue and persist its current read-only snapshot."""

    def __init__(self, github_client: GitHubClient, session: AsyncSession) -> None:
        self.github_client = github_client
        self.session = session

    async def ingest_issue(self, issue_ref: GitHubIssueRef) -> Issue:
        issue_data = await self.github_client.get_issue(issue_ref)
        if issue_data.is_pull_request:
            raise GitHubPullRequestError(
                "The GitHub URL points to a Pull Request, not a regular Issue"
            )
        comments_data = await self.github_client.get_issue_comments(issue_ref)
        repository_data = await self.github_client.get_repository(issue_ref)

        now = datetime.now(timezone.utc)

        try:
            repository = await self._upsert_repository(issue_ref, repository_data)
            issue = await self._upsert_issue(repository, issue_data, now)
            await self._upsert_comments(issue, comments_data, now)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        await self.session.refresh(issue)
        return issue

    async def _upsert_repository(
        self,
        issue_ref: GitHubIssueRef,
        repository_data: GitHubRepository,
    ) -> Repository:
        repository = await self.session.scalar(
            select(Repository).where(
                Repository.owner == issue_ref.owner,
                Repository.name == issue_ref.repository,
            )
        )

        if repository is None:
            repository = Repository(
                github_id=repository_data.github_id,
                owner=issue_ref.owner,
                name=issue_ref.repository,
                full_name=f"{issue_ref.owner}/{issue_ref.repository}",
                default_branch=repository_data.default_branch,
                description=repository_data.description,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            self.session.add(repository)
        else:
            repository.github_id = repository_data.github_id
            repository.default_branch = repository_data.default_branch
            repository.description = repository_data.description
            repository.updated_at = datetime.now(timezone.utc)

        await self.session.flush()
        return repository

    async def _upsert_issue(
        self,
        repository: Repository,
        issue_data: GitHubIssue,
        now: datetime,
    ) -> Issue:
        issue = await self.session.scalar(
            select(Issue).where(
                Issue.repository_id == repository.id,
                Issue.number == issue_data.number,
            )
        )

        values = {
            "github_issue_id": issue_data.github_id,
            "number": issue_data.number,
            "title": issue_data.title,
            "body": issue_data.body,
            "state": issue_data.state,
            "author": issue_data.author,
            "labels": [label.model_dump() for label in issue_data.labels],
            "is_pull_request": issue_data.is_pull_request,
            "html_url": issue_data.html_url,
            "github_created_at": issue_data.created_at,
            "github_updated_at": issue_data.updated_at,
            "github_closed_at": issue_data.closed_at,
            "raw_payload": issue_data.raw_payload,
            "updated_at": now,
        }

        if issue is None:
            issue = Issue(repository_id=repository.id, created_at=now, **values)
            self.session.add(issue)
        else:
            for key, value in values.items():
                setattr(issue, key, value)

        await self.session.flush()
        return issue

    async def _upsert_comments(
        self,
        issue: Issue,
        comments_data: list[GitHubComment],
        now: datetime,
    ) -> None:
        for comment_data in comments_data:
            comment = await self.session.scalar(
                select(IssueComment).where(
                    IssueComment.github_comment_id == comment_data.github_id,
                )
            )
            values = {
                "author": comment_data.author,
                "body": comment_data.body,
                "html_url": comment_data.html_url,
                "github_created_at": comment_data.created_at,
                "github_updated_at": comment_data.updated_at,
                "raw_payload": comment_data.raw_payload,
                "updated_at": now,
            }

            if comment is None:
                self.session.add(
                    IssueComment(
                        issue_id=issue.id,
                        github_comment_id=comment_data.github_id,
                        created_at=now,
                        **values,
                    )
                )
            else:
                comment.issue_id = issue.id
                for key, value in values.items():
                    setattr(comment, key, value)

        await self.session.flush()
