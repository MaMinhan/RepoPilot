from pydantic import BaseModel, ConfigDict, Field


class DocumentIndexResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: int
    source_url: str
    chunk_count: int
    embedding_model: str


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=10, ge=1, le=50)
    top_n: int = Field(default=5, ge=1, le=50)
    repository_id: int | None = Field(default=None, ge=1)


class SearchResult(BaseModel):
    content: str
    score: float
    bm25_score: float = 0.0
    rerank_score: float | None = None
    source_url: str
    document_id: int
    chunk_id: int
    chunk_index: int


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    retrieval_methods: list[str] = Field(default_factory=list)
    reranker_model: str | None = None
