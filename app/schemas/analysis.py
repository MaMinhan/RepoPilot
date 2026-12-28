from typing import Literal

from pydantic import BaseModel, Field


IssueCategory = Literal["bug", "feature_request", "documentation", "question", "other"]
Severity = Literal["low", "medium", "high", "critical", "unknown"]


class Citation(BaseModel):
    field: str
    evidence_id: str
    line: int = Field(ge=1)
    quote: str = ""
    source_url: str = ""


class AnalysisReportPayload(BaseModel):
    issue_category: IssueCategory
    severity: Severity
    summary: str = Field(min_length=1)
    information_sufficiency: str = Field(min_length=1)
    possible_causes: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list, max_length=5)
    uncertainties: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    reply_draft: str = Field(min_length=1)


class AnalysisReportResponse(BaseModel):
    report_id: int
    task_id: str
    model_name: str
    report: AnalysisReportPayload
