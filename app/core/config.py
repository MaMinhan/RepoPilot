from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env."""

    app_name: str = "RepoPilot AI"
    app_env: str = "development"
    redis_url: str = ""
    workbench_store: str = ""
    debug: bool = False
    github_token: str | None = None
    brave_search_api_key: str | None = None
    database_url: str = "postgresql+asyncpg://repilot:repilot@localhost:5432/repilot"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_api_key: str | None = None
    llm_model: str = "qwen-plus"
    analysis_input_chars: int = Field(default=24000, ge=3000)
    mcp_init_timeout: float = Field(default=15, gt=0, allow_inf_nan=False)
    mcp_tool_timeout: float = Field(default=90, gt=0, allow_inf_nan=False)
    revision_max_rounds: int = Field(default=2, ge=1, le=4)
    revision_timeout: float = Field(default=300, gt=0, allow_inf_nan=False)
    llm_timeout: float = 60.0
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None
    embedding_model: str = "text-embedding-v3"
    embedding_dimensions: int | None = None
    embedding_timeout: float = 60.0
    rerank_base_url: str | None = None
    rerank_api_key: str | None = None
    rerank_model: str = "qwen3-rerank"
    rerank_timeout: float = 60.0
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "repilot_chunks"
    qdrant_timeout: float = 10.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
