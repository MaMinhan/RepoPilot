from collections.abc import Iterable
from typing import Any

from qdrant_client import AsyncQdrantClient, models

from app.core.config import get_settings


class QdrantVectorStore:
    """Qdrant adapter for dense vectors and metadata payloads."""

    def __init__(
        self,
        *,
        url: str | None = None,
        collection_name: str | None = None,
        timeout: float | None = None,
        client: AsyncQdrantClient | None = None,
    ) -> None:
        settings = get_settings()
        self.collection_name = collection_name or settings.qdrant_collection
        self._owns_client = client is None
        self._client = client or AsyncQdrantClient(
            url=url or settings.qdrant_url,
            timeout=timeout or settings.qdrant_timeout,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.close()

    async def ensure_collection(self, *, vector_size: int) -> None:
        exists = await self._client.collection_exists(self.collection_name)
        if not exists:
            await self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )

        for field_name, field_schema in (
            ("repository_id", models.PayloadSchemaType.INTEGER),
            ("source_type", models.PayloadSchemaType.KEYWORD),
            ("issue_number", models.PayloadSchemaType.INTEGER),
        ):
            await self._client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field_name,
                field_schema=field_schema,
            )

    async def upsert(
        self,
        points: Iterable[models.PointStruct],
    ) -> None:
        await self._client.upsert(
            collection_name=self.collection_name,
            points=list(points),
            wait=True,
        )

    async def search(
        self,
        query_vector: list[float],
        *,
        limit: int = 20,
        query_filter: models.Filter | None = None,
    ) -> list[models.ScoredPoint]:
        result = await self._client.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )
        return list(result.points)
