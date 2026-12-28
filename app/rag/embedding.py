from collections.abc import Sequence
from typing import Any, Protocol

import httpx

from app.core.config import get_settings


class EmbeddingModel(Protocol):
    model_name: str

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class EmbeddingError(RuntimeError):
    pass


class OpenAICompatibleEmbeddingModel:
    """Embedding client for DashScope/Qwen's OpenAI-compatible endpoint."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        dimensions: int | None = None,
        timeout: float | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.embedding_model
        self.api_key = api_key if api_key is not None else (settings.embedding_api_key or settings.llm_api_key)
        self.base_url = (base_url or settings.embedding_base_url or settings.llm_base_url).rstrip("/")
        self.dimensions = dimensions if dimensions is not None else settings.embedding_dimensions
        self.timeout = timeout or settings.embedding_timeout
        self._client = client
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 10):
            vectors.extend(await self._embed(list(texts[start : start + 10])))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._embed([text])
        return vectors[0]

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        if not self.api_key:
            raise EmbeddingError("Embedding API key is not configured")
        payload: dict[str, Any] = {"model": self.model_name, "input": texts}
        if self.dimensions is not None:
            payload["dimensions"] = self.dimensions
        headers = {"Authorization": f"Bearer {self.api_key}"}
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        close_client = self._client is None
        try:
            response = await client.post(f"{self.base_url}/embeddings", headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:500]
            raise EmbeddingError(
                f"Embedding request failed with HTTP {exc.response.status_code}: {detail}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise EmbeddingError("Embedding request failed") from exc
        finally:
            if close_client:
                await client.aclose()

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or len(data) != len(texts):
            raise EmbeddingError("Embedding response has an unexpected data length")
        try:
            ordered = sorted(data, key=lambda item: item["index"])
            vectors = [item["embedding"] for item in ordered]
            if not all(isinstance(vector, list) and vector for vector in vectors):
                raise TypeError
            return [[float(value) for value in vector] for vector in vectors]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError("Embedding response has an invalid vector") from exc
