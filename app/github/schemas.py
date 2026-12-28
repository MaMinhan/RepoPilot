from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class GitHubLabel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    color: str | None = None


class GitHubRepository(BaseModel):
    model_config = ConfigDict(extra="ignore")

    github_id: int
    default_branch: str
    description: str | None
    raw_payload: dict[str, Any]


class GitHubIssue(BaseModel):
    """Normalized read-only representation of a GitHub Issue or Pull Request."""

    model_config = ConfigDict(extra="ignore")

    github_id: int
    number: int
    title: str
    body: str | None
    state: str
    author: str | None
    labels: list[GitHubLabel]
    is_pull_request: bool
    html_url: str
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    raw_payload: dict[str, Any]



class GitHubComment(BaseModel):
    """Normalized read-only representation of a GitHub Issue comment."""

    model_config = ConfigDict(extra="ignore")

    github_id: int
    author: str | None
    body: str
    html_url: str
    created_at: datetime
    updated_at: datetime
    raw_payload: dict[str, Any]
