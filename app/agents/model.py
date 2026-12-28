from collections.abc import Awaitable, Callable
from typing import Protocol

import httpx

from app.core.config import Settings


class AnalysisModel(Protocol):
    model_name: str

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        ...


class OpenAICompatibleAnalysisModel:
    """Minimal provider adapter for OpenAI-compatible chat completion APIs."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.model_name = settings.llm_model
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout,
            headers={
                "Authorization": f"Bearer {settings.llm_api_key or ''}",
                "Content-Type": "application/json",
            },
        )

    async def __aenter__(self) -> "OpenAICompatibleAnalysisModel":
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        if not self._client.headers.get("Authorization", "").strip("Bearer "):
            raise RuntimeError("LLM_API_KEY is not configured")

        response = await self._client.post(
            "/chat/completions",
            json={
                "model": self.model_name,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        response.raise_for_status()
        payload = response.json()
        from app.services.run_events import emit
        emit("llm_usage", total_tokens=(payload.get("usage") or {}).get("total_tokens"))
        try:
            return payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("LLM response has an invalid schema") from exc
