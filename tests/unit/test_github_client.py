from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest

from app.github.client import GitHubClient
from app.github.errors import (
    GitHubAPIError,
    GitHubNetworkError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from app.github.parser import GitHubIssueRef


ISSUE_REF = GitHubIssueRef(owner="encode", repository="httpx", issue_number=123)


def issue_payload(*, is_pull_request: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 123456,
        "number": 123,
        "title": "Improve timeout handling",
        "body": "The timeout behavior is unclear.",
        "state": "open",
        "user": {"login": "reporter"},
        "labels": [{"name": "bug", "color": "d73a4a", "extra": "ignored"}],
        "html_url": "https://github.com/encode/httpx/issues/123",
        "created_at": "2026-01-01T10:00:00Z",
        "updated_at": "2026-01-02T10:00:00Z",
        "closed_at": None,
    }
    if is_pull_request:
        payload["pull_request"] = {"url": "https://api.github.com/repos/encode/httpx/pulls/123"}
    return payload


def comment_payload(comment_id: int) -> dict[str, Any]:
    return {
        "id": comment_id,
        "user": {"login": f"user-{comment_id}"},
        "body": f"Comment {comment_id}",
        "html_url": f"https://github.com/encode/httpx/issues/123#issuecomment-{comment_id}",
        "created_at": "2026-01-03T10:00:00Z",
        "updated_at": "2026-01-03T10:00:00Z",
    }


async def run_with_handler(
    handler: Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]],
    callback: Callable[[GitHubClient], Awaitable[Any]],
) -> Any:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(
        base_url="https://api.github.com",
        transport=transport,
        headers=GitHubClient._build_headers("test-token"),
    ) as http_client:
        return await callback(GitHubClient(client=http_client))


@pytest.mark.asyncio
async def test_get_issue_sends_expected_request_and_maps_payload() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=issue_payload())

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue(ISSUE_REF)

    issue = await run_with_handler(handler, exercise)

    assert issue.github_id == 123456
    assert issue.title == "Improve timeout handling"
    assert issue.author == "reporter"
    assert issue.labels[0].name == "bug"
    assert issue.is_pull_request is False
    assert requests[0].method == "GET"
    assert requests[0].url.path == "/repos/encode/httpx/issues/123"
    assert requests[0].headers["authorization"] == "Bearer test-token"
    assert requests[0].headers["x-github-api-version"] == "2022-11-28"


@pytest.mark.asyncio
async def test_get_issue_identifies_pull_request_payload() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=issue_payload(is_pull_request=True))

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue(ISSUE_REF)

    issue = await run_with_handler(handler, exercise)

    assert issue.is_pull_request is True


@pytest.mark.asyncio
async def test_get_issue_comments_follows_pagination() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        page = request.url.params["page"]
        if page == "1":
            return httpx.Response(200, json=[comment_payload(1), comment_payload(2)])
        return httpx.Response(200, json=[comment_payload(3)])

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue_comments(ISSUE_REF, per_page=2)

    comments = await run_with_handler(handler, exercise)

    assert [comment.github_id for comment in comments] == [1, 2, 3]
    assert [request.url.params["page"] for request in requests] == ["1", "2"]
    assert all(request.url.params["per_page"] == "2" for request in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("per_page", [0, 101, -1])
async def test_get_issue_comments_rejects_invalid_page_size(per_page: int) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        pytest.fail("No HTTP request should be sent")

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue_comments(ISSUE_REF, per_page=per_page)

    with pytest.raises(ValueError, match="per_page"):
        await run_with_handler(handler, exercise)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "headers", "expected_error"),
    [
        (404, {}, GitHubNotFoundError),
        (403, {"x-ratelimit-remaining": "0"}, GitHubRateLimitError),
        (500, {}, GitHubAPIError),
    ],
)
async def test_get_issue_maps_http_errors(
    status_code: int,
    headers: dict[str, str],
    expected_error: type[GitHubAPIError],
) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, headers=headers, json={"message": "failure"})

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue(ISSUE_REF)

    with pytest.raises(expected_error) as exc_info:
        await run_with_handler(handler, exercise)

    assert exc_info.value.status_code == status_code


@pytest.mark.asyncio
async def test_get_issue_maps_network_errors() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue(ISSUE_REF)

    with pytest.raises(GitHubNetworkError, match="request failed"):
        await run_with_handler(handler, exercise)


@pytest.mark.asyncio
async def test_get_issue_rejects_invalid_json() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue(ISSUE_REF)

    with pytest.raises(GitHubAPIError, match="invalid JSON"):
        await run_with_handler(handler, exercise)


@pytest.mark.asyncio
async def test_get_issue_rejects_invalid_payload_schema() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": 1})

    async def exercise(client: GitHubClient) -> Any:
        return await client.get_issue(ISSUE_REF)

    with pytest.raises(GitHubAPIError, match="invalid schema"):
        await run_with_handler(handler, exercise)
