import pytest
from pydantic import ValidationError

from app.db.session import SessionFactory
from app.mcp_server import read_evidence
from app.schemas.task import TaskCreateRequest
from app.services.analysis_service import build_context
from app.services.task_service import TaskService


@pytest.mark.asyncio
async def test_description_only_is_persisted_and_citable_without_repository():
    payload = TaskCreateRequest(description="Import failed", stack_trace="line one\nline two")
    async with SessionFactory() as session:
        task = await TaskService(session).create_task(None, payload.model_dump(exclude_none=True))
        assert task.issue_id is None and task.repository_id is None
        _, sources = build_context(None, [], 24000, task.id, task.diagnostic_input)
        key = f"input-{task.id}"
        result = await read_evidence(key, start_line=2, line_count=2)
        assert result["lines"] == sources[key]["text"].splitlines()[1:3]
        assert result["lines"] == ["stack_trace: line one", "line two"]


def test_package_alone_does_not_create_an_empty_task():
    with pytest.raises(ValidationError):
        TaskCreateRequest(package="rich")


def test_invalid_model_citation_does_not_discard_diagnostic_report():
    from app.schemas.analysis import AnalysisReportPayload, Citation
    from app.services.analysis_service import validate_citations

    report = AnalysisReportPayload(
        issue_category="question", severity="unknown", summary="Import failed",
        information_sufficiency="limited", reply_draft="Check the interpreter.",
        citations=[
            Citation(field="summary", evidence_id="input-example", line=1),
            Citation(field="severity", evidence_id="input-example", line=9),
        ],
    )
    sources = {"input-example": {"text": "The interpreter could not import the dependency.", "source_url": "/example"}}
    validate_citations(report, sources, allow_partial=True)
    assert [c.quote for c in report.citations] == ["The interpreter could not import the dependency."]
    assert report.uncertainties


@pytest.mark.asyncio
async def test_supplemental_search_passes_diagnostic_package_and_version():
    from types import SimpleNamespace

    from app.services.revision import supplemental_search

    class Evidence:
        async def call(self, node, name, **args):
            assert node == "supplemental_search"
            assert name == "search_evidence"
            assert args["package"] == "httpx"
            assert args["version"] == "0.28.1"
            assert "HTTPStatusError" in args["query"]
            return {"results": []}

    runtime = SimpleNamespace(context=SimpleNamespace(
        evidence=Evidence(), title="HTTPStatusError", package="httpx", version="0.28.1"))
    result = await supplemental_search({"targets": {"summary": "Server returned 404"}}, runtime)
    assert result["chunks"] == []


def test_quote_quality_rejects_headings_and_exception_labels():
    from app.citation_quality import substantive_quote

    assert not substantive_quote("# How HTTPX handles response status codes")
    assert not substantive_quote("    * HTTPStatusError")
    assert substantive_quote("The response had an error HTTP status of 4xx or 5xx.")
