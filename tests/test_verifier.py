import json

import pytest

from app.agents.verifier import verify_report
from app.schemas.analysis import AnalysisReportPayload


class FakeVerifier:
    model_name = "test-verifier"

    def __init__(self, duplicate=False):
        self.duplicate = duplicate

    async def generate(self, *, system_prompt, user_prompt):
        pairs = json.loads(user_prompt)["pairs"]
        verdict = {"support": "partial", "overstates_certainty": True, "reason": "Tentative quote"}
        reviews = [{**verdict, "index": 0 if self.duplicate else pair["index"]} for pair in pairs]
        return json.dumps({"reviews": reviews[::-1], "reply_review": verdict})


@pytest.fixture
def report():
    fields = ["summary", "issue_category", "severity", "information_sufficiency", "summary"]
    return AnalysisReportPayload(
        summary="Cleanup failed", issue_category="bug", severity="medium",
        information_sufficiency="Limited", reply_draft="Confirmed",
        citations=[{"field": field, "line": 1, "evidence_id": str(i), "quote": "Possibly"}
                   for i, field in enumerate(fields)],
    )


@pytest.mark.asyncio
async def test_verdicts_keep_each_citation_even_for_shared_claim(report):
    result = await verify_report(1, report, FakeVerifier(), 24000)
    assert [review.citation for review in result.reviews] == report.citations
    assert result.reply_review.overstates_certainty


@pytest.mark.asyncio
async def test_duplicate_verdict_is_rejected(report):
    with pytest.raises(RuntimeError, match="invalid verdicts"):
        await verify_report(1, report, FakeVerifier(duplicate=True), 24000)


@pytest.mark.asyncio
async def test_input_limits_and_missing_evidence(report):
    with pytest.raises(ValueError, match="budget"):
        await verify_report(1, report, FakeVerifier(), 32)
    report.citations.clear()
    with pytest.raises(ValueError, match="lacks complete citations"):
        await verify_report(1, report, FakeVerifier(), 24000)


@pytest.mark.asyncio
async def test_window_preserves_anchor_and_includes_heading_body(report):
    from app.agents.verifier import review_sources

    for citation in report.citations:
        citation.line = 8
        citation.quote = "## Minimal reproduction"

    class Reader:
        async def call(self, node, tool, **args):
            assert (args["start_line"], args["line_count"]) == (4, 29)
            return {"start_line": 4, "evidence_id": args["evidence_id"], "source_url": "",
                    "lines": ["intro", "", "", "", "## Minimal reproduction", "example command"]}

    class Verifier(FakeVerifier):
        async def generate(self, *, system_prompt, user_prompt):
            for pair in json.loads(user_prompt)["pairs"]:
                assert pair["quote_line"] == 8
                assert pair["context"]["9"] == "example command"
            return await super().generate(system_prompt=system_prompt, user_prompt=user_prompt)

    result = await review_sources(1, report, Verifier(), 24000, Reader(), "test")
    assert result.reviews[0].context_lines == [4, 5, 6, 7, 9]


@pytest.mark.asyncio
async def test_code_presence_contradicts_absence_claim(report):
    report.information_sufficiency = "The cited section contains no actual code, steps, or output."
    windows = [{} for _ in report.citations]
    windows[3] = {20: "```bash", 21: "python example.py", 22: "```"}
    review = await verify_report(1, report, FakeVerifier(), 24000, windows)
    assert review.reviews[3].support == "insufficient"
    assert "21" in review.reviews[3].reason
