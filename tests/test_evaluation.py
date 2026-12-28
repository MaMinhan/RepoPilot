import math

import pytest

from app.evaluation import aggregate, audit, ranking


def test_ranking_cutoff_and_duplicates():
    scores = ranking(["x", "x", "a", "b"], {"a", "b"}, 2)
    assert scores["recall@2"] == scores["rr"] == .5
    assert scores["ndcg@2"] == pytest.approx(1 / (math.log2(3) + 1))
    assert ranking([], {"a"}, 1)["rr"] == 0
    assert ranking(["x", "a"], {"a"}, 1)["rr"] == .5


def test_missing_claim_and_overstatement():
    review = dict(citation={"field": "summary"}, support="supported", overstates_certainty=False)
    before = dict(reviews=[review, dict(review, overstates_certainty=True)], missing_citations=["cause"])
    after = dict(reviews=[review], missing_citations=[])
    run = dict(id="a", events=[], result=dict(before=before, after=after, status="revised"))
    row = audit(run)
    assert row["tokens"] is None
    run["events"] = [dict(kind="llm_usage", total_tokens=42), dict(kind="duration", seconds=2)]
    summary = aggregate([audit(run)])
    assert summary["before"]["faithfulness"] == summary["before"]["citation_support"] == .5
    assert summary["final"]["faithfulness"] == summary["revision_success"] == 1
    assert summary["tokens"]["mean"] == 42
    run["events"].append(dict(kind="attempt"))
    assert audit(run)["seconds"] is None


def test_no_revision_is_not_success():
    assert aggregate([])["revision_success"] is None


def test_labeled_corpus():
    from app.evaluation import CASES, CORPUS
    from app.rag.chunker import split_text

    assert len({case["id"] for case in CASES}) == len(CASES) == 50
    assert len({case["evidence_id"] for case in CASES}) == len(CASES)
    for case in CASES:
        doc = CORPUS[case["evidence_id"]]
        assert doc["url"] == case["official_url"]
        assert doc["url"].startswith(("https://docs.python.org/3.12/", "https://www.python-httpx.org/"))
        assert case["evidence"] and case["evidence"] in doc["text"]
        assert case["error"] and case["reproduction"]
    for name, doc in CORPUS.items():
        assert len(split_text(name + "\n" + doc["text"])) == 1


def test_ablation_same_depth():
    from app.ablation import metrics

    row = metrics(["b", "c", "a"], "a")
    assert row["mrr@10"] == pytest.approx(1/3)
    assert row["recall@1"] == 0
    assert row["recall@3"] == 1
    assert row["ndcg@3"] == .5
    assert metrics(list(range(11)), 10)["mrr@10"] == 0


def test_chinese_symptoms_and_full_queries_preserve_recall():
    from app.evaluation import CASES, retrieval

    symptoms = retrieval(CASES, 3, symptoms=True)["summary"]
    assert symptoms["bm25_exception"]["recall@3"] >= 0.30
    assert retrieval(CASES, 3)["summary"]["bm25_exception"]["recall@3"] == 1
