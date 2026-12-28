class GitHubAPIError(RuntimeError):
    """Base error for GitHub API failures."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GitHubNotFoundError(GitHubAPIError):
    """Raised when a GitHub resource does not exist or is not accessible."""


class GitHubRateLimitError(GitHubAPIError):
    """Raised when the GitHub API rate limit is exhausted."""


class GitHubNetworkError(GitHubAPIError):
    """Raised when the HTTP request cannot reach GitHub."""


class GitHubPullRequestError(GitHubAPIError):
    """Raised when a GitHub Issue URL resolves to a Pull Request."""
