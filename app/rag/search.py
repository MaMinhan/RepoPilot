from dataclasses import dataclass
import inspect
import re
from typing import Protocol

from qdrant_client import models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Document, DocumentChunk, Repository
from app.rag.bm25 import BM25Retriever
from app.rag.embedding import EmbeddingModel
from app.rag.reranker import LexicalReranker
from app.schemas.rag import SearchResult


class SearchVectorStore(Protocol):
    async def search(
        self,
        query_vector: list[float],
        *,
        limit: int = 20,
        query_filter: models.Filter | None = None,
    ) -> list[models.ScoredPoint]: ...


class RAGSearchService:
    def __init__(
        self,
        session: AsyncSession,
        embedding_model: EmbeddingModel,
        vector_store: SearchVectorStore,
        reranker: LexicalReranker | None = None,
        bm25: BM25Retriever | None = None,
    ) -> None:
        self.session = session
        self.embedding_model = embedding_model
        self.vector_store = vector_store
        self.reranker = reranker or LexicalReranker()
        self.bm25 = bm25 or BM25Retriever()

    async def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        top_n: int = 5,
        repository_id: int | None = None,
        rankings: dict[str, list[int]] | None = None,
    ) -> list[SearchResult]:
        if not query.strip():
            raise ValueError("query must not be empty")
        query_vector = await self.embedding_model.embed_query(query)
        query_filter = None
        if repository_id is not None:
            query_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="repository_id",
                        match=models.MatchValue(value=repository_id),
                    )
                ]
            )
        points = await self.vector_store.search(
            query_vector,
            limit=top_k,
            query_filter=query_filter,
        )
        chunks = (
            await self.session.scalars(
                select(DocumentChunk)
                .options(selectinload(DocumentChunk.document))
                .join(DocumentChunk.document)
                .where(
                    Document.repository_id == repository_id
                    if repository_id is not None
                    else True
                )
            )
        ).all()
        chunks_by_point_id = {chunk.qdrant_point_id: chunk for chunk in chunks}
        candidates_by_chunk_id: dict[int, _Candidate] = {}

        for point in points:
            chunk = chunks_by_point_id.get(str(point.id))
            if chunk is None:
                continue
            candidates_by_chunk_id[chunk.id] = _Candidate(
                chunk=chunk,
                vector_score=float(point.score),
            )
        bm25_scores = self.bm25.retrieve(query, chunks, top_k=top_k)
        for chunk_id, bm25_score in bm25_scores.items():
            candidate = candidates_by_chunk_id.get(chunk_id)
            if candidate is None:
                chunk = next(chunk for chunk in chunks if chunk.id == chunk_id)
                candidate = _Candidate(chunk=chunk)
                candidates_by_chunk_id[chunk_id] = candidate
            candidate.bm25_score = bm25_score

        results = [
            SearchResult(
                content=candidate.chunk.content,
                score=candidate.vector_score,
                bm25_score=candidate.bm25_score,
                source_url=candidate.chunk.document.source_url,
                document_id=candidate.chunk.document_id,
                chunk_id=candidate.chunk.id,
                chunk_index=candidate.chunk.chunk_index,
            )
            for candidate in candidates_by_chunk_id.values()
        ]
        results.sort(key=lambda result: max(result.score, result.bm25_score), reverse=True)
        if rankings is not None:
            rankings["bm25"] = list(bm25_scores)
            rankings["vector"] = [chunks_by_point_id[str(p.id)].id for p in points
                                  if str(p.id) in chunks_by_point_id]
            rankings["hybrid"] = [hit.chunk_id for hit in results]
        reranked = self.reranker.rerank(
            query,
            results[: top_k * 2],
            top_n=min(top_n, len(results)),
        )
        if inspect.isawaitable(reranked):
            return await reranked
        return reranked


@dataclass
class _Candidate:
    chunk: DocumentChunk
    vector_score: float = 0.0
    bm25_score: float = 0.0


def knowledge_scope(source=Document):
    """Restrict repository-free searches and citation reads to the shared KB."""
    return (source.source_type.in_(("doc", "release", "source")), Repository.owner == "kb")


async def retrieve_analysis_evidence(
    session: AsyncSession,
    query: str,
    repository_id: int | None = None,
    *,
    package: str | None = None,
    version: str | None = None,
) -> list[SearchResult]:
    """Retrieve a bounded set of related chunks from the knowledge base or issue's repository."""
    from contextlib import AsyncExitStack

    from app.rag.embedding import OpenAICompatibleEmbeddingModel
    from app.rag.reranker import DashScopeCrossEncoder
    from app.rag.vector_store import QdrantVectorStore

    if repository_id is None:
        filters = list(knowledge_scope())
        if package:
            filters.append(Document.raw_metadata["package"].as_string() == package)
        if version:
            filters.append(Document.raw_metadata["version"].as_string() == version)
        chunks = (await session.scalars(
            select(DocumentChunk).join(DocumentChunk.document).join(Repository,
                Repository.id == Document.repository_id).options(selectinload(DocumentChunk.document))
            .where(*filters)
        )).all()
        by_id = {chunk.id: chunk for chunk in chunks}
        ranked = rank_diagnostic(query, chunks)[:5]
        return [
            SearchResult(content=by_id[key].content, score=score, bm25_score=score,
                         source_url=by_id[key].document.source_url, document_id=by_id[key].document_id,
                         chunk_id=key, chunk_index=by_id[key].chunk_index)
            for key, score in ranked
        ]

    async with AsyncExitStack() as stack:
        embedding = OpenAICompatibleEmbeddingModel()
        stack.push_async_callback(embedding.close)
        store = QdrantVectorStore()
        stack.push_async_callback(store.close)
        reranker = DashScopeCrossEncoder()
        stack.push_async_callback(reranker.close)
        service = RAGSearchService(session, embedding, store, reranker=reranker)
        return await service.search(query, top_k=10, top_n=5, repository_id=repository_id)


def prioritize_exceptions(query, scores, by_id):
    exceptions = set(re.findall(r"\b[A-Z]\w*(?:Error|Exception|Timeout|Warning)\b", query))
    return sorted(
        scores.items(),
        key=lambda item: (
            bool(exceptions.intersection(re.findall(r"\w+", by_id[item[0]].content))),
            item[1],
        ),
        reverse=True,
    )


# Translate diagnostic concepts into document vocabulary, never into verdicts.
# Keep the original query for Chinese documents and literal API references.
_DIAGNOSTIC_TERMS = {
    "连接池": "connection pool acquire", "连接": "connection", "代理": "proxy",
    "接收": "receiving", "发送": "sending", "超时": "timed out",
    "重定向": "redirects", "协议": "protocol", "响应": "response",
    "请求体": "request content", "流式": "streaming", "响应流": "stream response",
    "状态码": "status", "域名": "domain", "端口": "port",
    "文件": "file", "目录": "directory", "不存在": "not found",
    "已存在": "exists", "已经存在": "exists", "权限": "permission",
    "模块": "module", "导入": "import", "依赖": "module",
    "局部变量": "local variable", "未定义": "name not found",
    "赋值": "assignment", "属性": "attribute", "索引": "index",
    "浮点": "floating point", "除数": "division", "递归": "recursion",
    "断言": "assert", "缩进": "indentation", "语法": "syntax",
    "弱引用": "weak reference", "缓冲区": "buffer", "迭代": "iterator",
    "正则": "regular expression", "编码": "encoding", "解码": "decoding",
    "压缩包": "archive", "序列化": "serialization", "填充": "padded",
    "配置段": "section", "分区": "section", "标题": "header",
    "重复": "duplicate", "主键": "primary key constraint",
    "占位符": "placeholders", "前缀长度": "prefix length",
}


def rank_diagnostic(query: str, chunks) -> list[tuple[int, float]]:
    explicit_error = re.search(
        r"[A-Z][A-Za-z0-9_]*(?:Error|Exception|Timeout|Warning)\b|\w+\.[A-Z][a-zA-Z0-9_]+:",
        query,
    )
    if not explicit_error:
        terms = [value for key, value in _DIAGNOSTIC_TERMS.items() if key in query]
        query = " ".join([query, *terms])
    scores = BM25Retriever().retrieve(query, chunks, top_k=len(chunks))
    return prioritize_exceptions(query, scores, {chunk.id: chunk for chunk in chunks})
