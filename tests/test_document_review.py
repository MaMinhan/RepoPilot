import pytest
from app.agents.document_agent import Discovery

from app.api.v1 import document_review
from app.api.v1.knowledge import KnowledgeDocumentInput, KnowledgeSyncResponse


@pytest.mark.asyncio
async def test_only_approved_document_reaches_knowledge_index(monkeypatch):
    indexed = []

    async def find(*args):
        return Discovery("python", "3.12", [
            (KnowledgeDocumentInput(title=name, source_url=f"https://example.com/{name}", content=name), "Relevant")
            for name in ("first", "second")
        ])

    async def sync(proposal, session):
        indexed.extend(doc.title for doc in proposal.documents)
        return KnowledgeSyncResponse(package=proposal.package, version=proposal.version,
                                     documents_indexed=len(proposal.documents), chunks_indexed=1)

    monkeypatch.setattr(document_review, "find_documents", find)
    monkeypatch.setattr(document_review, "sync_knowledge_base", sync)
    query = document_review.DocumentQuery(error="example", package="python", version="3.12")
    rejected = await document_review.propose(query)
    assert rejected["documents"] and not indexed
    await document_review.decide(rejected["id"], document_review.DocumentDecision(selected=set()), None)
    assert not indexed
    proposed = await document_review.propose(query)
    await document_review.decide(proposed["id"], document_review.DocumentDecision(selected={1}), None)
    assert indexed == ["second"]


@pytest.mark.asyncio
async def test_web_search_only_fetches_version_matched_official_pages(monkeypatch):
    from app.agents import document_agent

    async def discover(*args):
        return {"results": [
            {"title": "Untrusted", "url": "https://docs.python.org.example/3.12/library/decimal.html"},
            {"title": "Wrong version", "url": "https://docs.python.org/3.13/library/decimal.html"},
            {"title": "Decimal", "url": "https://docs.python.org/3.12/library/decimal.html"},
        ]}

    fetched = []

    class Client:
        async def get(self, url):
            import httpx

            fetched.append(url)
            return httpx.Response(200, text="<main><p>Decimal accepts strings.</p></main>",
                                  request=httpx.Request("GET", url))

    monkeypatch.setattr(document_agent, "discover_web", discover)
    docs = await document_agent.web_candidates(
        Client(), "python", "3.12", "python/cpython", ["v3.12.0"], ["decimal"],
    )
    assert fetched == ["https://docs.python.org/3.12/library/decimal.html"]
    assert [doc.content for doc in docs] == ["Decimal accepts strings."]
