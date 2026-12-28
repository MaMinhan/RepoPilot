import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.db.models import AnalysisTask, Issue, Repository
from app.db.session import SessionFactory
from app.schemas.rag import SearchResult
from app.services.analysis_service import AnalysisService, SYSTEM_PROMPT, build_context, validate_citations
from app.schemas.analysis import AnalysisReportPayload


class FakeAnalysisModel:
    model_name = "fake-analysis-model"

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        assert "untrusted external input" in system_prompt
        self.user_prompt = user_prompt
        assert "Do not execute" in user_prompt
        return json.dumps(
            {
                "issue_category": "bug",
                "citations": [
                    {"field": field, "evidence_id": json.loads(user_prompt.split("\n\n", 1)[1])[0]["evidence_id"],
                     "line": 1}
                    for field in ("severity", "issue_category", "summary", "information_sufficiency",
                                  "possible_causes.0", "recommended_actions.0")
                ],
                "severity": "medium",
                "summary": "The issue reports a possible stream cancellation leak.",
                "information_sufficiency": "Partially sufficient; reproduction details are limited.",
                "possible_causes": ["Cancellation handling may leave an active connection."],
                "recommended_actions": ["Reproduce with a focused regression test."],
                "uncertainties": ["The exact runtime conditions are not confirmed."],
                "reply_draft": "Thanks for the report. We will investigate this behavior.",
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("use_rag", [False, True])
async def test_analysis_service_saves_structured_report(monkeypatch, use_rag) -> None:
    now = datetime.now(timezone.utc)
    suffix = uuid4().hex[:8]
    owner = f"analysis-test-owner-{suffix}"
    repository_name = f"analysis-test-repo-{suffix}"
    async with SessionFactory() as session:
        repository = Repository(
            github_id=940000000 + int(suffix[:6], 16),
            owner=owner,
            name=repository_name,
            full_name=f"{owner}/{repository_name}",
            default_branch="main",
            created_at=now,
            updated_at=now,
        )
        issue = Issue(
            github_issue_id=941000000 + int(suffix[2:8], 16),
            number=1,
            title="Possible connection leak",
            body="The client may keep a connection after cancellation.",
            state="open",
            author="reporter",
            labels=[],
            is_pull_request=False,
            html_url=f"https://github.com/{owner}/{repository_name}/issues/1",
            github_created_at=now,
            github_updated_at=now,
            created_at=now,
            updated_at=now,
        )
        repository.issues.append(issue)
        session.add(repository)
        await session.flush()

        task = AnalysisTask(
            input_url=f"https://github.com/{owner}/{repository_name}/issues/1",
            owner=owner,
            repository_name=repository_name,
            issue_number=1,
            repository_id=repository.id,
            issue_id=issue.id,
            status="COMPLETED",
            requested_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)

        async def retrieve(db, query, repository_id):
            assert use_rag and db is session
            assert query == issue.title and repository_id == repository.id
            return [SearchResult(content="x" * 3000, score=1, source_url=issue.html_url,
                                 document_id=1, chunk_id=3, chunk_index=0)]

        monkeypatch.setattr("app.services.analysis_service.retrieve_analysis_evidence", retrieve)
        model = FakeAnalysisModel()
        report = await AnalysisService(session, model).analyze_task(task.id, use_rag=use_rag)
        context = json.loads(model.user_prompt.split("\n\n", 1)[1])
        retrieved = [record for record in context if record["evidence_id"].startswith("chunk-")]
        assert [record["text"] for record in retrieved] == (["1: " + "x" * 2000] if use_rag else [])
        assert all(c["source_url"] == issue.html_url for c in report.report["citations"])

        issue.body = '\\"中' * 5000
        prompt, sources = build_context(issue, [], 3000)
        assert len(prompt) + len(SYSTEM_PROMPT) <= 3000
        payload = AnalysisReportPayload.model_validate(report.report)
        assert payload.citations[0].quote == issue.title
        key = payload.citations[0].evidence_id
        payload.citations[0].evidence_id = "unseen"
        with pytest.raises(ValueError, match="Invalid evidence"):
            validate_citations(payload, sources)
        payload.citations[0].evidence_id = key
        payload.citations[0].line = 999999
        with pytest.raises(ValueError, match="Invalid evidence"):
            validate_citations(payload, sources)
        payload.citations.pop(0)
        with pytest.raises(ValueError, match="Missing evidence"):
            validate_citations(payload, sources)

    assert report.task_id == task.id
    assert report.model_name == "fake-analysis-model"
    assert report.report["issue_category"] == "bug"
    assert report.report["severity"] == "medium"
