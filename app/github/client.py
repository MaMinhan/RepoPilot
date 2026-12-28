from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import ValidationError

from app.github.errors import (
    GitHubAPIError,
    GitHubNetworkError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from app.github.parser import GitHubIssueRef
from app.github.schemas import GitHubComment, GitHubIssue, GitHubLabel, GitHubRepository


class GitHubClient:
    """Async, read-only client for the GitHub REST API."""

    def __init__(
        self,
        token: str | None = None,
        *,
        base_url: str = "https://api.github.com",
        timeout: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers=self._build_headers(token),
        )

    @staticmethod
    def _build_headers(token: str | None) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def __aenter__(self) -> "GitHubClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get_json(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        try:
            response = await self._client.get(path, params=params)
        except httpx.RequestError as exc:
            raise GitHubNetworkError(f"GitHub request failed: {exc}") from exc

        if response.status_code == 404:
            raise GitHubNotFoundError(
                "GitHub resource was not found",
                status_code=response.status_code,
            )

        if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":
            raise GitHubRateLimitError(
                "GitHub API rate limit exceeded",
                status_code=response.status_code,
            )

        if response.is_error:
            detail = response.text[:500]
            raise GitHubAPIError(
                f"GitHub API returned HTTP {response.status_code}: {detail}",
                status_code=response.status_code,
            )

        try:
            return response.json()
        except ValueError as exc:
            raise GitHubAPIError("GitHub API returned invalid JSON") from exc

    async def get_issue(self, issue_ref: GitHubIssueRef) -> GitHubIssue:
        payload = await self._get_json(
            f"/repos/{issue_ref.owner}/{issue_ref.repository}/issues/{issue_ref.issue_number}"
        )
        return self._parse_issue(payload)

    async def get_repository(self, issue_ref: GitHubIssueRef) -> GitHubRepository:
        payload = await self._get_json(f"/repos/{issue_ref.owner}/{issue_ref.repository}")
        if not isinstance(payload, dict):
            raise GitHubAPIError("GitHub repository response must be an object")

        try:
            return GitHubRepository(
                github_id=payload["id"],
                default_branch=payload["default_branch"],
                description=payload.get("description"),
                raw_payload=payload,
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise GitHubAPIError("GitHub repository response has an invalid schema") from exc

    async def iter_issue_comments(
        self,
        issue_ref: GitHubIssueRef,
        *,
        per_page: int = 100,
    ) -> AsyncIterator[GitHubComment]:
        if not 1 <= per_page <= 100:
            raise ValueError("per_page must be between 1 and 100")

        page = 1
        while True:
            payload = await self._get_json(
                f"/repos/{issue_ref.owner}/{issue_ref.repository}/issues/"
                f"{issue_ref.issue_number}/comments",
                params={"page": page, "per_page": per_page},
            )
            if not isinstance(payload, list):
                raise GitHubAPIError("GitHub comments response must be a list")

            for item in payload:
                yield self._parse_comment(item)

            if len(payload) < per_page:
                break
            page += 1

    async def get_issue_comments(
        self,
        issue_ref: GitHubIssueRef,
        *,
        per_page: int = 100,
    ) -> list[GitHubComment]:
        return [comment async for comment in self.iter_issue_comments(issue_ref, per_page=per_page)]

    @staticmethod
    def _parse_issue(payload: Any) -> GitHubIssue:
        if not isinstance(payload, dict):
            raise GitHubAPIError("GitHub issue response must be an object")

        user = payload.get("user") or {}
        labels = payload.get("labels") or []
        try:
            return GitHubIssue(
                github_id=payload["id"],
                number=payload["number"],
                title=payload["title"],
                body=payload.get("body"),
                state=payload["state"],
                author=user.get("login"),
                labels=[GitHubLabel.model_validate(label) for label in labels],
                is_pull_request="pull_request" in payload,
                html_url=payload["html_url"],
                created_at=payload["created_at"],
                updated_at=payload["updated_at"],
                closed_at=payload.get("closed_at"),
                raw_payload=payload,
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise GitHubAPIError("GitHub issue response has an invalid schema") from exc

    @staticmethod
    def _parse_comment(payload: Any) -> GitHubComment:
        if not isinstance(payload, dict):
            raise GitHubAPIError("GitHub comment response must be an object")

        user = payload.get("user") or {}
        try:
            return GitHubComment(
                github_id=payload["id"],
                author=user.get("login"),
                body=payload["body"],
                html_url=payload["html_url"],
                created_at=payload["created_at"],
                updated_at=payload["updated_at"],
                raw_payload=payload,
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise GitHubAPIError("GitHub comment response has an invalid schema") from exc
