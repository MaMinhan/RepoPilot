"""Run an isolated ablation against the production RAG pipeline."""
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from statistics import mean
from uuid import uuid4

from qdrant_client import AsyncQdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Document, DocumentChunk, Repository
from app.db.session import engine
from app.evaluation import CASES, CORPUS, ranking
from app.rag.chunker import split_text
from app.rag.embedding import OpenAICompatibleEmbeddingModel
from app.rag.indexing import DocumentIndexingService
from app.rag.reranker import DashScopeCrossEncoder
from app.rag.search import RAGSearchService
from app.rag.vector_store import QdrantVectorStore


class BatchedDocuments:
    """Reuse the provider's batch embeddings for per-document indexing."""
    def __init__(self, model_name, vectors):
        self.model_name = model_name
        self.vectors = vectors

    async def embed_documents(self, texts):
        return [self.vectors[t] for t in texts]


def metrics(ids, target):
    result = {}
    for k in (1, 3, 5, 10):
        result.update(ranking(ids[:10], {target}, k))
    result["mrr@10"] = result.pop("rr")
    return result


async def experiment(session, store, embedding, reranker):
    now = datetime.now(timezone.utc)
    name = store.collection_name
    repo = Repository(owner="benchmark", name=name, full_name="benchmark/"+name,
                      github_id=-int(uuid4().hex[:15], 16), created_at=now, updated_at=now)
    session.add(repo)
    await session.flush()
    documents = {key: key + "\n" + doc["text"] for key, doc in CORPUS.items()}
    texts = [chunk.content for text in documents.values() for chunk in split_text(text)]
    if len(texts) != len(documents):
        raise ValueError("Benchmark expects one chunk per reference")
    vectors = await embedding.embed_documents(texts)
    batched = BatchedDocuments(embedding.model_name, dict(zip(texts, vectors, strict=True)))
    index = DocumentIndexingService(session, batched, store)
    for key, text in documents.items():
        url = CORPUS[key]["url"]
        # HTTPX publishes all classes under a single URL without class anchors.
        if key.startswith("httpx."):
            url += "#:~:text=" + key.split(".")[1]
        await index.index_document(repository_id=repo.id, source_type="doc", source_url=url,
                                   title=key, content=text)
    lookup = dict((await session.execute(select(DocumentChunk.id, Document.title)
                  .join(DocumentChunk.document).where(Document.repository_id == repo.id))).all())
    if set(lookup.values()) != set(documents):
        raise ValueError("Index does not match corpus")
    search = RAGSearchService(session, embedding, store, reranker)
    rows = []
    for case in CASES:
        key = case["evidence_id"]
        if case["evidence"] not in documents[key] or case["official_url"] != CORPUS[key]["url"]:
            raise ValueError(case["id"])
        query = case["description"] + " " + case["error"]
        stages = {}
        hits = await search.search(query, repository_id=repo.id, top_k=10, top_n=10, rankings=stages)
        stages["rerank"] = [hit.chunk_id for hit in hits]
        orders = {method: [lookup[i] for i in ids[:10]] for method, ids in stages.items()}
        rows.append(dict(case=case["id"], target=key, rankings=orders))
    summary = {}
    for method in rows[0]["rankings"]:
        scores = [metrics(row["rankings"][method], row["target"]) for row in rows]
        summary[method] = {metric: mean(s[metric] for s in scores) for metric in scores[0]}
    return dict(queries=len(rows), chunks=len(texts), embedding=embedding.model_name,
                dimensions=len(vectors[0]), reranker=reranker.model_name,
                sha256=hashlib.sha256(json.dumps([CASES,CORPUS]).encode()).hexdigest(),
                summary=summary, rows=rows)


async def main():
    client = AsyncQdrantClient(url=get_settings().qdrant_url)
    name = "ablation_" + uuid4().hex
    store = QdrantVectorStore(client=client, collection_name=name)
    embedding = OpenAICompatibleEmbeddingModel()
    reranker = DashScopeCrossEncoder()
    try:
        async with engine.connect() as conn:
            async with AsyncSession(bind=conn, expire_on_commit=False,
                                    join_transaction_mode="create_savepoint") as session:
                transaction = await conn.begin()
                try:
                    report = await experiment(session, store, embedding, reranker)
                finally:
                    await transaction.rollback()
        print(json.dumps(report, indent=2))
    finally:
        if await client.collection_exists(name):
            await client.delete_collection(name)
        await client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
