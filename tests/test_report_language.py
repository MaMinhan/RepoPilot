import json

import pytest

from app.schemas.analysis import AnalysisReportPayload, Citation
from app.services.report_language import chinese_report


@pytest.mark.asyncio
async def test_report_translation_preserves_evidence_and_enum_values():
    class Translator:
        async def generate(self, *, system_prompt, user_prompt):
            assert json.loads(user_prompt) == ["The request returned a 404.", "What was the URL?"]
            return '{"translations":["请求返回了 404。","请提供请求地址。"]}'

    report = AnalysisReportPayload(
        summary="The request returned a 404.", issue_category="question", severity="unknown",
        information_sufficiency="信息不足", reply_draft="请提供日志。",
        follow_up_questions=["What was the URL?"],
        citations=[Citation(field="summary", evidence_id="input-1", line=2, quote="404 Not Found")],
    )
    translated = await chinese_report(report, Translator())
    assert translated.summary == "请求返回了 404。"
    assert translated.follow_up_questions == ["请提供请求地址。"]
    assert translated.issue_category == report.issue_category
    assert translated.citations == report.citations
    assert report.summary == "The request returned a 404."
