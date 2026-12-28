import re
from collections.abc import Sequence
from typing import Any

import httpx

from app.core.config import get_settings
from app.schemas.rag import SearchResult


class LexicalReranker:
    """Transparent reranker baseline for the Qdrant candidate set.

    It combines the vector score with query-term coverage. This is intentionally
    deterministic and dependency-free; a cross-encoder can replace it later.
    """

    def rerank(
        self,
        query: str,
        candidates: list[SearchResult],
        *,
        top_n: int,
    ) -> list[SearchResult]:
        query_terms = _terms(query)
        ranked: list[tuple[float, int, SearchResult]] = []
        for position, candidate in enumerate(candidates):
            content_terms = _terms(candidate.content)
            coverage = (
                len(query_terms.intersection(content_terms)) / len(query_terms)
                if query_terms
                else 0.0
            )
            phrase_bonus = 0.1 if query.strip().lower() in candidate.content.lower() else 0.0
            rerank_score = 0.7 * candidate.score + 0.3 * min(1.0, coverage + phrase_bonus)
            ranked.append((rerank_score, position, candidate))

        ranked.sort(key=lambda item: (-item[0], item[1]))
        return [
            candidate.model_copy(update={"rerank_score": round(score, 6)})
            for score, _, candidate in ranked[:top_n]
        ]


class RerankError(RuntimeError):
    pass


class DashScopeCrossEncoder:
    """Qwen Cross-Encoder reranker using DashScope's rerank API."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        timeout: float | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.rerank_model
        self.api_key = api_key if api_key is not None else (settings.rerank_api_key or settings.llm_api_key)
        self.base_url = (
            base_url
            or settings.rerank_base_url
            or "https://dashscope.aliyuncs.com/compatible-api/v1"
        ).rstrip("/")
        self.timeout = timeout or settings.rerank_timeout
        self._client = client
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()

    async def rerank(
        self,
        query: str,
        candidates: Sequence[SearchResult],
        *,
        top_n: int,
    ) -> list[SearchResult]:
        if not candidates:
            return []
        if not self.api_key:
            raise RerankError("Rerank API key is not configured")
        payload: dict[str, Any] = {
            "model": self.model_name,
            "query": query,
            "documents": [candidate.content for candidate in candidates],
            "top_n": min(top_n, len(candidates)),
            "return_documents": False,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        client = self._client or httpx.AsyncClient(timeout=self.timeout)
        close_client = self._client is None
        try:
            response = await client.post(
                f"{self.base_url}/reranks", headers=headers, json=payload
            )
            response.raise_for_status()
            body = response.json()
        except httpx.HTTPStatusError as exc:
            raise RerankError(
                f"Rerank request failed with HTTP {exc.response.status_code}: "
                f"{exc.response.text[:500]}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise RerankError("Rerank request failed") from exc
        finally:
            if close_client:
                await client.aclose()

        ranked = body.get("results") if isinstance(body, dict) else None
        if not isinstance(ranked, list):
            raise RerankError("Rerank response has no results array")
        try:
            return [
                candidates[int(item["index"])].model_copy(
                    update={"rerank_score": float(item["relevance_score"])}
                )
                for item in ranked[:top_n]
            ]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RerankError("Rerank response has invalid results") from exc


def _terms(text: str) -> set[str]:
    return {term.lower() for term in re.findall(r"\w+", text, flags=re.UNICODE)}
