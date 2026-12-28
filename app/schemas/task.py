from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


TaskStatus = Literal[
    "PENDING",
    "RUNNING",
    "WAITING_FOR_INPUT",
    "WAITING_FOR_APPROVAL",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    issue_url: str | None = Field(default=None, min_length=1, max_length=1000)
    description: str | None = Field(default=None, min_length=1, max_length=16000)
    stack_trace: str | None = Field(default=None, max_length=32000)
    package: str | None = Field(default=None, max_length=255)
    version: str | None = Field(default=None, max_length=255)
    environment: str | None = Field(default=None, max_length=2000)
    related_link: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_input(self):
        if not self.description and not self.issue_url:
            raise ValueError("请填写问题描述或 GitHub Issue 链接")
        return self


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str = Field(validation_alias="id")
    input_url: str | None
    owner: str | None
    repository_name: str | None
    issue_number: int | None
    repository_id: int | None
    issue_id: int | None
    status: TaskStatus
    current_step: str | None
    error_message: str | None
    requested_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
