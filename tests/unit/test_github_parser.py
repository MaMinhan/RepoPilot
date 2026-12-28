import pytest

from app.github.parser import (
    GitHubIssueRef,
    InvalidGitHubIssueUrl,
    parse_github_issue_url,
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://github.com/encode/httpx/issues/123",
            GitHubIssueRef(owner="encode", repository="httpx", issue_number=123),
        ),
        (
            "https://github.com/encode/httpx/issues/123/",
            GitHubIssueRef(owner="encode", repository="httpx", issue_number=123),
        ),
        (
            "  https://github.com/encode/httpx/issues/1  ",
            GitHubIssueRef(owner="encode", repository="httpx", issue_number=1),
        ),
        (
            "HTTPS://GITHUB.COM/encode/httpx/ISSUES/42?source=search#comment",
            GitHubIssueRef(owner="encode", repository="httpx", issue_number=42),
        ),
        (
            "https://github.com/my-org/my_repo-2/issues/999999999",
            GitHubIssueRef(owner="my-org", repository="my_repo-2", issue_number=999999999),
        ),
        (
            "https://github.com/encode/httpx/issues/0007",
            GitHubIssueRef(owner="encode", repository="httpx", issue_number=7),
        ),
    ],
    ids=[
        "normal",
        "trailing-slash",
        "surrounding-whitespace",
        "uppercase-query-and-fragment",
        "repository-name-boundary",
        "leading-zero-number",
    ],
)
def test_parse_valid_issue_urls(url: str, expected: GitHubIssueRef) -> None:
    assert parse_github_issue_url(url) == expected


@pytest.mark.parametrize(
    "value",
    [
        None,
        123,
        object(),
    ],
    ids=["none", "integer", "object"],
)
def test_reject_non_string_values(value: object) -> None:
    with pytest.raises(InvalidGitHubIssueUrl, match="URL must be a string"):
        parse_github_issue_url(value)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "https://github.com/encode/httpx/issues",
        "https://github.com/encode/httpx/issues/",
        "https://github.com/encode/httpx/issues/1/extra",
        "https://github.com//httpx/issues/1",
        "https://github.com/encode//issues/1",
    ],
    ids=[
        "empty",
        "whitespace-only",
        "missing-number",
        "empty-number",
        "extra-path-segment",
        "missing-owner",
        "missing-repository",
    ],
)
def test_reject_invalid_path_shapes(url: str) -> None:
    with pytest.raises(InvalidGitHubIssueUrl):
        parse_github_issue_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/encode/httpx/issues/1",
        "ftp://github.com/encode/httpx/issues/1",
        "github.com/encode/httpx/issues/1",
    ],
    ids=["http", "ftp", "missing-scheme"],
)
def test_reject_non_https_urls(url: str) -> None:
    with pytest.raises(InvalidGitHubIssueUrl, match="HTTPS"):
        parse_github_issue_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/encode/httpx/issues/1",
        "https://www.github.com/encode/httpx/issues/1",
        "https://github.com.evil.example/encode/httpx/issues/1",
        "https://github.evil.example/encode/httpx/issues/1",
    ],
    ids=["gitlab", "www-subdomain", "lookalike-domain", "evil-subdomain"],
)
def test_reject_non_github_hosts(url: str) -> None:
    with pytest.raises(InvalidGitHubIssueUrl, match="github.com"):
        parse_github_issue_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://user:password@github.com/encode/httpx/issues/1",
        "https://user@github.com/encode/httpx/issues/1",
        "https://github.com:8443/encode/httpx/issues/1",
        "https://github.com:abc/encode/httpx/issues/1",
    ],
    ids=["credentials", "username", "custom-port", "invalid-port"],
)
def test_reject_credentials_and_custom_ports(url: str) -> None:
    with pytest.raises(InvalidGitHubIssueUrl):
        parse_github_issue_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/encode/httpx/pull/1",
        "https://github.com/encode/httpx/issue/1",
        "https://github.com/encode/httpx/issues/abc",
        "https://github.com/encode/httpx/issues/1.5",
        "https://github.com/encode/httpx/issues/+1",
        "https://github.com/encode/httpx/issues/-1",
        "https://github.com/encode/httpx/issues/0",
        "https://github.com/encode/httpx/issues/ 1",
        "https://github.com/encode/httpx/issues/%31",
    ],
    ids=[
        "pull-request",
        "singular-issue-segment",
        "non-numeric-number",
        "decimal-number",
        "plus-number",
        "negative-number",
        "zero-number",
        "embedded-whitespace",
        "encoded-number",
    ],
)
def test_reject_invalid_issue_resource_or_number(url: str) -> None:
    with pytest.raises(InvalidGitHubIssueUrl):
        parse_github_issue_url(url)
