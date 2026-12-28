from dataclasses import dataclass
from urllib.parse import urlparse


class InvalidGitHubIssueUrl(ValueError):
    """Raised when a URL is not a valid GitHub Issue URL."""


@dataclass(frozen=True, slots=True)
class GitHubIssueRef:
    owner: str
    repository: str
    issue_number: int


def parse_github_issue_url(url: str) -> GitHubIssueRef:
    """
    Parse a GitHub Issue URL.

    Accepted format:

        https://github.com/{owner}/{repository}/issues/{number}
    """
    if not isinstance(url, str):
        raise InvalidGitHubIssueUrl("URL must be a string")

    normalized_url = url.strip()
    try:
        parsed = urlparse(normalized_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise InvalidGitHubIssueUrl("URL contains an invalid host or port") from exc

    if parsed.scheme.lower() != "https":
        raise InvalidGitHubIssueUrl("GitHub Issue URL must use HTTPS")

    if hostname is None or hostname.lower() != "github.com":
        raise InvalidGitHubIssueUrl("URL must belong to github.com")

    if parsed.username or parsed.password or port:
        raise InvalidGitHubIssueUrl("URL must not contain credentials or a custom port")

    path_parts = [part for part in parsed.path.split("/") if part]

    if len(path_parts) != 4:
        raise InvalidGitHubIssueUrl(
            "URL must match /{owner}/{repository}/issues/{number}"
        )

    owner, repository, resource_type, issue_number_text = path_parts

    if resource_type.lower() != "issues":
        raise InvalidGitHubIssueUrl("URL must point to a GitHub Issue")

    if not owner or not repository:
        raise InvalidGitHubIssueUrl("Owner and repository are required")

    if (
        not issue_number_text.isascii()
        or not issue_number_text.isdecimal()
        or int(issue_number_text) <= 0
    ):
        raise InvalidGitHubIssueUrl("Issue number must be a positive integer")

    return GitHubIssueRef(
        owner=owner,
        repository=repository,
        issue_number=int(issue_number_text),
    )
