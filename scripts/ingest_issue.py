import argparse
import asyncio

from app.core.config import get_settings
from app.db.session import SessionFactory
from app.github.client import GitHubClient
from app.github.ingestion import GitHubIngestionService
from app.github.parser import parse_github_issue_url


async def ingest_issue(issue_url: str) -> None:
    settings = get_settings()
    issue_ref = parse_github_issue_url(issue_url)

    async with GitHubClient(token=settings.github_token) as github_client:
        async with SessionFactory() as session:
            service = GitHubIngestionService(github_client, session)
            issue = await service.ingest_issue(issue_ref)

    print(
        f"Ingested {issue_ref.owner}/{issue_ref.repository}#{issue.number}: "
        f"{issue.title} (pull_request={issue.is_pull_request})"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest a GitHub Issue into PostgreSQL")
    parser.add_argument("issue_url", help="GitHub Issue URL")
    args = parser.parse_args()
    asyncio.run(ingest_issue(args.issue_url))


if __name__ == "__main__":
    main()
