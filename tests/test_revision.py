import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

from app.mcp_client import EvidenceClient

import pytest

from app.schemas.analysis import AnalysisReportPayload
from app.schemas.rag import SearchResult
from app.services.revision import revise_report


class WorkflowModel:
    model_name = "workflow-test"

    def __init__(self, clean=False):
        self.clean = clean
        self.calls = 0

    async def generate(self, *, system_prompt, user_prompt):
        data = json.loads(user_prompt)
        self.calls += 1
        if "targets" in data:
            assert list(data["targets"]) == ["summary"]
            assert any(s.get("field") == "summary" and s.get("line") == 2
                       and s["quote"] == "The next request exhibited the same symptom." for s in data["sources"])
            return json.dumps({"edits": [{"field": "summary", "claim": "The client may have stalled here.",
                                          "source": next(s["id"] for s in data["sources"]
                                                         if s["quote"] == "The client may have stalled here.")}],
                               "reply_draft": "A stall is possible"})
        supported = {"reason": "Observed", "support": "supported", "overstates_certainty": False}
        reviews = []
        for p in data["pairs"]:
            review = dict(supported, index=p["index"])
            if p["field"] == "summary" and not self.clean:
                review.update(support="partial", overstates_certainty=True)
            reviews.append(review)
        return json.dumps({"reviews": reviews, "reply_review": supported})


@pytest.mark.asyncio
@pytest.mark.parametrize("clean,limit", [(True, 1), (False, 1), (False, 3)])
async def test_supervisor_bounds_revisions(monkeypatch, clean, limit):
    fields = ["summary", "issue_category", "severity", "information_sufficiency"]
    report = AnalysisReportPayload(summary="Stalled", issue_category="bug", severity="low",
                                   information_sufficiency="limited", reply_draft="Stalled",
                                   citations=[{"field": f, "line": 1, "evidence_id": "issue-1",
                                               "quote": "The request waited without making progress.", "source_url": "original"} for f in fields])
    queries = []

    class Session:
        async def call_tool(self, tool, args):
            assert args["repository_id"] == 12
            if tool == "search_evidence":
                queries.append(args["query"])
                body = {"results": [SearchResult(content="The client may have stalled here.", score=1, source_url="new",
                                                 document_id=1, chunk_id=7, chunk_index=0).model_dump()]}
            else:
                assert tool == "read_evidence"
                new = args["evidence_id"] == "chunk-7"
                body = {**args, "source_url": "new" if new else "original",
                        "lines": ["The client may have stalled here." if new else "The request waited without making progress.", "The next request exhibited the same symptom."]}
            return SimpleNamespace(isError=False, structuredContent=body)

    @asynccontextmanager
    async def connect(repository_id):
        yield EvidenceClient(Session(), repository_id)

    monkeypatch.setattr("app.services.revision.open_evidence_client", connect)
    model = WorkflowModel(clean)
    result = await revise_report(None, 12, "title", 1, report, model, 24000, max_rounds=limit)
    assert report.summary == "Stalled"
    assert sum(call.tool == "read_evidence" for call in result.tool_calls) == (4 if clean else 4 + 4 * min(limit, 2))
    if clean:
        assert result.node_trace == ["initial_review"]
        assert result.status == "unchanged" and not queries and model.calls == 1
    else:
        rounds = min(limit, 2)
        assert result.node_trace == ["initial_review"] + [
            "supplemental_search", "analysis_revision", "final_review"
        ] * rounds
        assert result.stop_reason == ("no_progress" if limit == 3 else "limit")
        assert result.status == "needs_review" and len(queries) == rounds and model.calls == 1 + 2 * rounds
        assert result.report.summary == "The client may have stalled here."
        citation = next(c for c in result.report.citations if c.field == "summary")
        assert (citation.evidence_id, citation.line, citation.source_url) == ("chunk-7", 1, "new")
