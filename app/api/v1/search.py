from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
from app.core.config import get_settings
from app.rag.embedding import EmbeddingError, OpenAICompatibleEmbeddingModel
from app.rag.reranker import DashScopeCrossEncoder, RerankError
from app.rag.search import RAGSearchService
from app.rag.vector_store import QdrantVectorStore
from app.schemas.rag import SearchRequest, SearchResponse


router = APIRouter(prefix="/search", tags=["rag"])


@router.post("", response_model=SearchResponse)
async def search(
    payload: SearchRequest,
    session: AsyncSession = Depends(db_session),
) -> SearchResponse:
    settings = get_settings()
    if not (settings.embedding_api_key or settings.llm_api_key):
        raise HTTPException(status_code=503, detail="Embedding API key is not configured")

    embedding_model = OpenAICompatibleEmbeddingModel()
    vector_store = QdrantVectorStore()
    reranker = DashScopeCrossEncoder()
    try:
        results = await RAGSearchService(
            session, embedding_model, vector_store, reranker=reranker
        ).search(
            payload.query,
            top_k=payload.top_k,
            top_n=payload.top_n,
            repository_id=payload.repository_id,
        )
    except (EmbeddingError, RerankError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        await embedding_model.close()
        await vector_store.close()
        await reranker.close()

    return SearchResponse(
        query=payload.query,
        results=results,
        retrieval_methods=["bm25", "dense_vector"],
        reranker_model=reranker.model_name,
    )
